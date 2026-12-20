"""Telegram maker setup and media routing."""

import base64
import hmac
import json
import logging
import os
import re
import time
import unicodedata
import uuid

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from common import tg, desk
from common.bedrock import brainstorm
from common.aws import bucket_name, get_param, get_param_or_default, table
from common.i18n import msg
from tg_webhook import settings, orders, reset
from common import studio
from common import conversation, guide

LOG = logging.getLogger(__name__)
LANGUAGES = {"hi": "हिन्दी", "en": "English", "ta": "தமிழ்", "te": "తెలుగు", "mr": "मराठी", "bn": "বাংলা"}
UPI_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{1,63}@[a-zA-Z][a-zA-Z0-9.-]{1,63}$")


def _chat_key(chat_id):
    """Return the transient chat partition key."""
    return f"CHAT#{chat_id}"


def _setup(chat_id):
    """Fetch the maker's current setup step."""
    item = (
        table().get_item(Key={"pk": _chat_key(chat_id), "sk": "SETUP"}, ConsistentRead=True).get("Item")
    )
    return item if item and item["ttl"] > time.time() else None


def _set_setup(chat_id, stage, **fields):
    """Save a resumable onboarding step for one week."""
    item = {
        "pk": _chat_key(chat_id),
        "sk": "SETUP",
        "stage": stage,
        "ttl": int(time.time()) + 7 * 86400,
        **fields,
    }
    table().put_item(Item=item)


def _profile(chat_id):
    """Look up the immutable profile using the maker's chat id."""
    response = table().query(
        IndexName="GSI1", KeyConditionExpression=Key("gsi1pk").eq(_chat_key(chat_id)), Limit=1
    )
    if response.get("Items"):
        # A deleted shop may briefly remain in GSI1 after a reset.
        profile = (
            table()
            .get_item(Key={"pk": response["Items"][0]["pk"], "sk": "PROFILE"}, ConsistentRead=True)
            .get("Item")
        )
        if profile and str(profile.get("chatId")) == str(chat_id):
            return profile
    # A GSI is eventually consistent; consult the strongly consistent owner
    # immediately after account creation instead of offering another signup.
    owner = (
        table().get_item(Key={"pk": _chat_key(chat_id), "sk": "OWNER"}, ConsistentRead=True).get("Item")
    )
    if owner:
        return (
            table()
            .get_item(Key={"pk": f"M#{owner['slug']}", "sk": "PROFILE"}, ConsistentRead=True)
            .get("Item")
        )
    return None


def _url(slug):
    """Return the hosted store or a non-secret placeholder."""
    base = get_param_or_default(
        os.environ.get("WEB_URL_PARAM", "/ribbon/web_url"), "https://ribbon.example.com"
    ).rstrip("/")
    return f"{base}/s/{slug}"


def _slug(name):
    """Make a stable collision-resistant ASCII slug, including non-Latin names."""
    base = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]+", "-", base).strip("-")[:38] or "shop"
    return f"{base}-{uuid.uuid4().hex[:4]}"


def _create_profile(chat_id, setup, upi):
    """Claim the chat exactly once and create its one store atomically."""
    slug = _slug(setup["name"])
    profile = {
        "pk": f"M#{slug}",
        "sk": "PROFILE",
        "slug": slug,
        "name": setup["name"],
        "chatId": str(chat_id),
        "lang": setup["lang"],
        "upiVpa": upi,
        "upiType": setup.get("upiType", "unknown"),
        "gsi1pk": _chat_key(chat_id),
        "gsi1sk": "PROFILE",
    }
    owner = {"pk": _chat_key(chat_id), "sk": "OWNER", "slug": slug}
    client = boto3.client("dynamodb")
    from boto3.dynamodb.types import TypeSerializer

    serializer = TypeSerializer()
    serialize = lambda item: {key: serializer.serialize(value) for key, value in item.items()}
    try:
        client.transact_write_items(
            TransactItems=[
                {
                    "Put": {
                        "TableName": os.environ["TABLE"],
                        "Item": serialize(owner),
                        "ConditionExpression": "attribute_not_exists(pk)",
                    }
                },
                {
                    "Put": {
                        "TableName": os.environ["TABLE"],
                        "Item": serialize(profile),
                        "ConditionExpression": "attribute_not_exists(pk)",
                    }
                },
            ]
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "TransactionCanceledException":
            raise
        # A retried UPI message must never create a second store.
        owner = table().get_item(Key={"pk": _chat_key(chat_id), "sk": "OWNER"}).get("Item")
        if not owner:
            raise
        profile = table().get_item(Key={"pk": f"M#{owner['slug']}", "sk": "PROFILE"}).get("Item")
        if not profile:
            raise
    table().delete_item(Key={"pk": _chat_key(chat_id), "sk": "SETUP"})
    return profile


def _start(chat_id):
    """Resume onboarding or show the one existing store."""
    profile = _profile(chat_id)
    if profile:
        tg.send_message(
            chat_id,
            f"{msg(profile['lang'], 'existing')}\n"
            f"<b>{tg.escape(profile['name'])}</b>\n{tg.escape(_url(profile['slug']))}\n\n"
            + (
                "What would you like to work on? Ask a question, send a voice note or choose below."
                if profile.get("live")
                else "Your link will open once we publish. What’s the first thing you sell? Just tell me its name, and I’ll help with the details."
            ),
            conversation.home()
            if profile.get("live")
            else [[dict(text="Personalize my shop", callback_data="cfg:open:setup")]],
        )
        return
    setup = _setup(chat_id)
    if setup and setup["stage"] == "upi":
        _ask_upi(chat_id, setup["lang"], setup["name"])
    elif setup and setup["stage"] in {"name", "name_voice"}:
        _show_chat(chat_id, setup)
    else:
        _set_setup(chat_id, "language")
        keyboard = [
            [{"text": label, "callback_data": f"lang:{code}"}] for code, label in LANGUAGES.items()
        ]
        tg.send_message(chat_id, msg("en", "choose_language"), keyboard)


def _save_media(chat_id, profile, kind, file_id, content_type):
    """Store maker media privately and return its stable object key."""
    data = tg.get_file_bytes(file_id)
    if len(data) > 12 * 1024 * 1024:
        raise ValueError("Media file exceeds limit")
    scope = profile["slug"] if profile else f"pending-{chat_id}"
    extension = "ogg" if kind in {"voice", "welcome"} else "jpg"
    key = f"media/{kind}/{scope}/{uuid.uuid4().hex}.{extension}"
    boto3.client("s3").put_object(Bucket=bucket_name(), Key=key, Body=data, ContentType=content_type)
    return key


def _begin_name_transcription(chat_id, key, lang, job):
    """Asynchronously transcribe a voice shop name during setup."""
    table().put_item(
        Item={
            "pk": f"JOB#{job}",
            "sk": "META",
            "chatId": str(chat_id),
            "kind": "setup_name",
            "started": time.time_ns(),
            "ttl": int(time.time()) + 31 * 86400,
        }
    )
    language = {
        "hi": "hi-IN",
        "en": "en-IN",
        "ta": "ta-IN",
        "te": "te-IN",
        "mr": "mr-IN",
        "bn": "bn-IN",
    }[lang]
    boto3.client("transcribe").start_transcription_job(
        TranscriptionJobName=job,
        LanguageCode=language,
        MediaFormat="ogg",
        Media={"MediaFileUri": f"s3://{bucket_name()}/{key}"},
        OutputBucketName=bucket_name(),
        OutputKey=f"transcripts/{job}.json",
    )


def _show_chat(chat_id, setup):
    """Resume the last exchange with buttons bound to this turn."""
    lang = setup["lang"]
    history = setup.get("history", [])
    last = history[-1] if history else {}
    reply = tg.escape(last.get("reply", msg(lang, "shop_name")))
    keyboard = [
        [{"text": name, "callback_data": f"pick:{setup['turn']}:{i}"}]
        for i, name in enumerate(last.get("names", []))
    ]
    if keyboard:
        reply += "\n\n" + msg(lang, "confirm")
    elif not history:
        keyboard = [[{"text": msg(lang, "ideas"), "callback_data": "ideas"}]]
    tg.send_message(chat_id, reply, keyboard)


def _ask_upi(chat_id, lang, name):
    """Keep payment details outside the model conversation."""
    tg.send_message(
        chat_id,
        f"<b>{tg.escape(name)}</b>\nIs this a personal or merchant UPI account?\n{msg(lang, 'upi')}",
        settings.buttons("upi:", settings.UPI)
        + [[{"text": msg(lang, "rethink"), "callback_data": "rethink"}]],
    )


def _choose(chat_id, setup, name):
    """Only an explicit selection or /name advances setup."""
    _set_setup(chat_id, "upi", lang=setup["lang"], name=name, history=setup.get("history", []))
    _ask_upi(chat_id, setup["lang"], name)


def _chat(chat_id, setup, text):
    """Share bounded conversational memory across voice and typed turns."""
    lang, history = setup["lang"], setup.get("history", [])
    text = text.strip()[:600]
    if not text or "@" in text:
        tg.send_message(chat_id, msg(lang, "shop_name"))
        return
    try:
        reply, names = brainstorm(LANGUAGES[lang], history, text, text == msg(lang, "brainstorm"))
    except Exception as exc:
        LOG.warning("Shop brainstorming unavailable (%s)", type(exc).__name__)
        reply, names = msg(lang, "fallback"), []
    state = {
        "lang": lang,
        "turn": uuid.uuid4().hex[:10],
        "history": history[-4:] + [{"user": text, "reply": reply, "names": names}],
    }
    _set_setup(chat_id, "name", **state)
    _show_chat(chat_id, state)


def complete_name(chat_id, text, job=None):
    """Feed the latest voice note into the same conversation as text."""
    setup = _setup(chat_id)
    if not setup or setup["stage"] != "name_voice" or setup.get("job") != job:
        return
    _set_setup(
        chat_id, "name", lang=setup["lang"], history=setup.get("history", []), turn=setup.get("turn", "")
    )
    _chat(chat_id, setup, text)


def _text(chat_id, text, profile):
    """Handle onboarding text; later catalog text uses the shared route."""
    if profile:
        route_text(chat_id, text)
        return
    setup = _setup(chat_id)
    if not setup:
        _start(chat_id)
    elif setup["stage"] in {"name", "name_voice"}:
        _chat(chat_id, setup, text)
    elif setup["stage"] == "upi":
        upi = text.strip()
        if upi.lower() in settings.UPI:
            _set_setup(
                chat_id,
                "upi",
                lang=setup["lang"],
                name=setup["name"],
                upiType=upi.lower(),
                history=setup.get("history", []),
            )
            return tg.send_message(chat_id, msg(setup["lang"], "upi"))
        if conversation.QUESTION.search(text) or guide.SKIP.fullmatch(text):
            return tg.send_message(
                chat_id,
                "Your UPI ID tells customers where to pay. Find it under your profile in your UPI app. A personal or merchant ID works. I need the ID to open checkout, never a PIN or OTP. You can come back with /start.",
            )
        if not UPI_RE.fullmatch(upi):
            tg.send_message(chat_id, msg(setup["lang"], "invalid_upi"))
            return
        created = _create_profile(chat_id, setup, upi)
        tg.send_message(
            chat_id,
            f"{msg(created['lang'], 'ready')}\n{tg.escape(_url(created['slug']))}",
            [
                [
                    dict(text="Personalize shop", callback_data="cfg:open:setup"),
                    dict(text="Skip for now", callback_data="cfg:open:done"),
                ]
            ],
        )
    else:
        tg.send_message(chat_id, msg("en", "choose_language"))


def route_text(chat_id, text):
    """Route onboarded makers through catalog extraction."""
    desk.handle(chat_id, _profile(chat_id), text)


def catalog_voice(chat_id, profile, key, message_id):
    """Record routing metadata before starting the asynchronous job."""
    job = "ribbon-catalog-" + uuid.uuid4().hex
    table().put_item(
        Item={
            "pk": "JOB#" + job,
            "sk": "META",
            "chatId": str(chat_id),
            "messageId": message_id,
            "kind": "catalog",
            "maker": profile["pk"],
            "started": time.time_ns(),
            "ttl": int(time.time()) + 31 * 86400,
        }
    )
    boto3.client("transcribe").start_transcription_job(
        TranscriptionJobName=job,
        LanguageCode=profile["lang"] + "-IN",
        MediaFormat="ogg",
        Media={"MediaFileUri": f"s3://{bucket_name()}/{key}"},
        OutputBucketName=bucket_name(),
        OutputKey=f"transcripts/{job}.json",
    )


def _callback(callback):
    """Always answer button taps, even stale or unexpected ones."""
    data = callback.get("data", "")
    chat_id = callback["message"]["chat"]["id"]
    tg.answer_callback(callback["id"])
    if (
        callback.get("from", {}).get("id", chat_id) != chat_id
        or callback["message"]["chat"].get("type", "private") != "private"
    ):
        return
    state = table().get_item(Key=reset.key(chat_id), ConsistentRead=True).get("Item")
    if reset.active(state):
        return
    if data.startswith("reset:"):
        if callback.get("from", {}).get("id") == chat_id and not callback["from"].get("is_bot"):
            return reset.tap(chat_id, state, data)
        return
    if data.startswith(("ord:", "bank:", "dash:", "cfg:", "promo:", "talk:", "tracking:")):
        profile = _profile(chat_id)
        if not profile:
            return
        table().delete_item(Key=dict(pk=_chat_key(chat_id), sk="OPTIONS"))
        if data.startswith("tracking:"):
            return orders.confirm_tracking(chat_id, profile, data[9:])
        if data.startswith("talk:"):
            return conversation.callback(chat_id, profile, data[5:])
        if data.startswith("promo:"):
            return studio.queue(chat_id, profile, data[6:])
        if data == "cfg:open:setup":
            return settings.screen(chat_id, "fulfilment", True)
        if data.startswith("cfg:"):
            return settings.callback(chat_id, profile, _setup(chat_id), data)
        if data.startswith("dash:"):
            return orders.dashboard(chat_id, profile, data)
        return orders.callback(chat_id, profile, data)
    if data.startswith(("c:", "q:")):
        profile = _profile(chat_id)
        if profile:
            desk.callback(chat_id, profile, data)
        return
    setup = _setup(chat_id)
    if not setup or _profile(chat_id):
        return
    if data.startswith("upi:") and setup["stage"] == "upi" and data[4:] in settings.UPI:
        _set_setup(
            chat_id,
            "upi",
            lang=setup["lang"],
            name=setup["name"],
            upiType=data[4:],
            history=setup.get("history", []),
        )
        tg.send_message(chat_id, msg(setup["lang"], "upi"))
    elif data.startswith("lang:") and setup["stage"] == "language" and data[5:] in LANGUAGES:
        _set_setup(chat_id, "name", lang=data[5:])
        _show_chat(chat_id, {"lang": data[5:]})
    elif data == "rethink" and setup["stage"] == "upi":
        _set_setup(
            chat_id,
            "name",
            lang=setup["lang"],
            history=setup.get("history", []),
            turn=uuid.uuid4().hex[:10],
        )
        tg.send_message(chat_id, msg(setup["lang"], "shop_name"))
    elif setup["stage"] == "name":
        if data == "ideas":
            _chat(chat_id, setup, msg(setup["lang"], "brainstorm"))
        elif data.startswith("pick:") and setup.get("history"):
            for i, name in enumerate(setup["history"][-1]["names"]):
                if data == f"pick:{setup['turn']}:{i}":
                    _choose(chat_id, setup, name)
                    break


def _message(message):
    """Route a private maker's commands, text and media."""
    chat = message["chat"]
    if chat.get("type", "private") != "private":
        return
    chat_id = chat["id"]
    text = message.get("text", "")
    if message.get("from", {}).get("id", chat_id) != chat_id:
        return
    state = table().get_item(Key=reset.key(chat_id), ConsistentRead=True).get("Item")
    if text in ("/reset", "RESET", "/restart") and (
        message.get("from", {}).get("id") != chat_id
        or message.get("forward_origin")
        or message.get("forward_date")
        or message.get("from", {}).get("is_bot")
    ):
        return
    if reset.handle(chat_id, state, text):
        return
    if text in ("/start", "/restart") or text.startswith("/start "):
        _start(chat_id)
        return
    profile = _profile(chat_id)
    setup = None if profile else _setup(chat_id)
    if profile:
        if text.startswith("/"):
            table().delete_item(Key=dict(pk=_chat_key(chat_id), sk="OPTIONS"))
        if text.split(" ", 1)[0] in ("/promote", "/share", "/campaigns"):
            settings.clear(chat_id)
            return studio.route(chat_id, profile, text)
        if text == "/cancel":
            settings.clear(chat_id)
            for sk in ("PROMO_INPUT", "PENDING", "DRAFT", "LAST_PHOTO", "DIALOG"):
                table().delete_item(Key=dict(pk=_chat_key(chat_id), sk=sk))
            return tg.send_message(chat_id, "Cancelled.")
        if text == "/summary":
            return orders.summary(chat_id, profile)
        if text == "/orders":
            return orders.listing(chat_id, profile, "all", 0)
        if text in ("/settings", "/contact", "/avatar"):
            settings.screen(
                chat_id, {"/settings": "menu", "/contact": "contact", "/avatar": "avatar"}[text]
            )
            return
        if not text.startswith("/"):
            if text:
                pending = (
                    table()
                    .get_item(Key=dict(pk=_chat_key(chat_id), sk="PENDING"), ConsistentRead=True)
                    .get("Item")
                )
                if pending and pending["ttl"] > time.time() and pending.get("kind") == "tracking":
                    if conversation.SKIP.fullmatch(text):
                        table().delete_item(Key=dict(pk=_chat_key(chat_id), sk="PENDING"))
                        if pending.get("ship") and text.lower() != "cancel":
                            return tg.send_message(
                                chat_id,
                                "Send this order without tracking?",
                                [
                                    [
                                        dict(
                                            text="Confirm dispatch",
                                            callback_data=f"ord:{pending['orderId']}:ship",
                                        )
                                    ]
                                ],
                            )
                        return tg.send_message(chat_id, "Okay, I’ll leave tracking unchanged.")
                    if text.startswith("https://") or not conversation.QUESTION.search(text):
                        return orders.review_tracking(chat_id, pending, text)
            setting = _setup(chat_id)
            if setting and setting["stage"] == "config":
                if text and guide.SKIP.fullmatch(text):
                    return settings.advance(chat_id, setting)
                if (
                    text
                    and not conversation.QUESTION.search(text)
                    and settings.typed_choice(chat_id, profile, setting, text)
                ):
                    return
                if not (text and conversation.QUESTION.search(text)) and not (
                    "voice" in message and setting["field"] != "welcome"
                ):
                    return settings.input_message(
                        chat_id, profile, setting, message, _save_media, UPI_RE
                    )
    if setup and setup["stage"] in {"name", "name_voice"} and text.startswith("/name "):
        name = text[6:].strip()
        if 0 < len(name) <= 80 and name.isprintable() and "@" not in name:
            _choose(chat_id, setup, name)
        else:
            _show_chat(chat_id, setup)
    elif profile and text == "/help":
        tg.send_message(chat_id, msg(profile["lang"], "catalog_help"))
    elif profile and text == "/stock":
        desk.stock(chat_id, profile)
    elif profile and text == "/welcome":
        _set_setup(chat_id, text[1:], lang=profile["lang"])
        tg.send_message(
            chat_id, msg(profile["lang"], "welcome_next" if text == "/welcome" else "avatar_next")
        )
    elif "voice" in message:
        if message["voice"].get("duration", 0) > 60:
            return tg.send_message(chat_id, "Please send a voice note under 60 seconds.")
        if profile:
            pending = _setup(chat_id)
            kind = "welcome" if pending and pending["stage"] == "welcome" else "voice"
            key = _save_media(chat_id, profile, kind, message["voice"]["file_id"], "audio/ogg")
            if kind == "welcome":
                table().update_item(
                    Key={"pk": profile["pk"], "sk": "PROFILE"},
                    UpdateExpression="SET welcomeVoiceKey = :k",
                    ExpressionAttributeValues={":k": key},
                )
                table().delete_item(Key={"pk": _chat_key(chat_id), "sk": "SETUP"})
                tg.send_message(chat_id, msg(profile["lang"], "welcome_saved"))
            else:
                tg.send_message(chat_id, msg(profile["lang"], "saved_voice"))
                try:
                    catalog_voice(chat_id, profile, key, message.get("message_id", 0))
                except ClientError:
                    tg.send_message(chat_id, "Couldn't start transcription. Please type your message.")
        elif setup and setup["stage"] in {"name", "name_voice"}:
            key = _save_media(chat_id, None, "voice", message["voice"]["file_id"], "audio/ogg")
            job = f"ribbon-name-{uuid.uuid4().hex}"
            _set_setup(
                chat_id,
                "name_voice",
                lang=setup["lang"],
                job=job,
                history=setup.get("history", []),
                turn=setup.get("turn", ""),
            )
            _begin_name_transcription(chat_id, key, setup["lang"], job)
            tg.send_message(chat_id, msg(setup["lang"], "saved_voice"))
        else:
            _start(chat_id)
    elif "photo" in message:
        if not profile:
            _start(chat_id)
            return
        pending = _setup(chat_id)
        kind = "avatars" if pending and pending["stage"] == "avatar" else "photos"
        key = _save_media(chat_id, profile, kind, message["photo"][-1]["file_id"], "image/jpeg")
        if kind == "avatars":
            table().update_item(
                Key={"pk": profile["pk"], "sk": "PROFILE"},
                UpdateExpression="SET avatarKey = :k",
                ExpressionAttributeValues={":k": key},
            )
            table().delete_item(Key={"pk": _chat_key(chat_id), "sk": "SETUP"})
            tg.send_message(chat_id, msg(profile["lang"], "avatar_saved"))
        else:
            # Phase 3 can attach a photo sent before OR after the product text.
            table().put_item(
                Item={
                    "pk": _chat_key(chat_id),
                    "sk": "LAST_PHOTO",
                    "key": key,
                    "ttl": int(time.time()) + 600,
                }
            )
            if message.get("caption"):
                desk.handle(chat_id, profile, message["caption"])
            else:
                tg.send_message(
                    chat_id,
                    msg(profile["lang"], "saved_photo"),
                    [[dict(text="Use on an existing product", callback_data="talk:upload")]],
                )
                desk.attach(chat_id, key)
    elif text and not text.startswith("/"):
        _text(chat_id, text, profile)
    elif not profile:
        _start(chat_id)


def lambda_handler(event, context):
    """Verify the secret, acknowledge quickly, then process asynchronously."""
    if "_ribbon_internal" in event and "requestContext" not in event:
        _process_update(event["_ribbon_internal"])
        return {"statusCode": 200, "body": "ok"}
    headers = {key.lower(): value for key, value in (event.get("headers") or {}).items()}
    provided = headers.get("x-telegram-bot-api-secret-token", "")
    try:
        expected = get_param(os.environ.get("TG_SECRET_PARAM", "/ribbon/telegram_secret"))
    except Exception as exc:
        LOG.error("Webhook secret unavailable (%s)", type(exc).__name__)
        return {"statusCode": 503, "body": "Unavailable"}
    if not hmac.compare_digest(provided, expected):
        return {"statusCode": 401, "body": "Unauthorized"}
    try:
        raw = event.get("body") or "{}"
        if event.get("isBase64Encoded"):
            raw = base64.b64decode(raw)
        update = json.loads(raw)
        if not isinstance(update, dict):
            raise ValueError("Invalid update")
        function = os.environ.get("AWS_LAMBDA_FUNCTION_NAME")
        if function:
            boto3.client("lambda").invoke(
                FunctionName=function,
                InvocationType="Event",
                Payload=json.dumps({"_ribbon_internal": update}).encode(),
            )
        else:
            # Local tests can route without a network or Lambda service.
            _process_update(update)
    except (ValueError, TypeError):
        LOG.warning("Malformed Telegram update")
    except Exception as exc:
        LOG.error("Telegram dispatch failed (%s)", type(exc).__name__)
        return {"statusCode": 503, "body": "Unavailable"}
    return {"statusCode": 200, "body": "ok"}


def _process_update(update):
    """Perform idempotent maker-side work after the webhook is acknowledged."""
    try:
        update_id = update.get("update_id")
        if update_id is not None:
            try:
                table().put_item(
                    Item={"pk": f"TGUPDATE#{update_id}", "sk": "SEEN", "ttl": int(time.time()) + 86400},
                    ConditionExpression="attribute_not_exists(pk)",
                )
            except ClientError as exc:
                if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                    return
                raise
        if "callback_query" in update:
            _callback(update["callback_query"])
        elif "message" in update:
            _message(update["message"])
    except (ValueError, KeyError, TypeError):
        LOG.warning("Malformed Telegram update")
    except Exception as exc:
        # urllib exceptions may contain the Telegram token in their URL.
        LOG.error("Telegram update processing failed (%s)", type(exc).__name__)
