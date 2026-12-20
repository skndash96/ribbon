"""Asynchronous Telegram marketing studio. No catalog write path."""

import io
import logging
import time
import uuid
from pathlib import Path
from urllib.parse import quote

import boto3
from PIL import Image, ImageOps
from common import db, tg
from common import guide
from common.aws import table, bucket_name, get_param_or_default
from common.catalog import effective_price, today
from marketing.art import DEFAULT_STYLE, STYLES, SIZES, render
from marketing.copywriter import KINDS, FORMATS, LANGS, compose, availability, safe


def button(label, cmd):
    return dict(text=label, callback_data="promo:" + cmd)


def grid(mapping, prefix):
    keys = [button(label, prefix + key) for key, label in mapping.items()]
    return [keys[i : i + 2] for i in range(0, len(keys), 2)]


def image(key, scope):
    if not key or not key.startswith(scope):
        return None
    try:
        obj = boto3.client("s3").get_object(Bucket=bucket_name(), Key=key)
        if obj["ContentLength"] > 12 * 1024 * 1024:
            return None
        source = Image.open(io.BytesIO(obj["Body"].read()), formats=("JPEG", "PNG", "WEBP"))
        if source.width * source.height > 30000000:
            return None
        source.thumbnail((2200, 2200))
        return ImageOps.exif_transpose(source).convert("RGB")
    except Exception as e:
        logging.warning("Photo unavailable: %s", type(e).__name__)
        return None


def campaign(profile, items, draft):
    slug = profile["slug"]
    url = (
        get_param_or_default("/ribbon/web_url", "https://ribbon.example.com").rstrip("/") + "/s/" + slug
    )
    data, caption, selected = compose(profile, draft, items, url)
    fmt = draft["format"]
    formats = ["square", "portrait", "story"] if fmt == "all" else [fmt] if fmt in SIZES else []
    files = {}
    if formats:
        photos = []
        for p in [p for p in selected if p.get("photoKey")][:3]:
            pic = image(p["photoKey"], f"media/photos/{slug}/")
            if pic is not None:
                photos.append(pic)
        avatar = image(profile.get("avatarKey"), f"media/avatars/{slug}/")
        for name in formats:
            raw = render(data, draft["style"], name, photos, avatar)
            key = f"marketing/{slug}/{draft['id']}/{name}.png"
            boto3.client("s3").put_object(
                Bucket=bucket_name(), Key=key, Body=raw, ContentType="image/png"
            )
            files[name] = key
    return caption, files


def show(chat, draft):
    prefix = draft["id"] + ":"
    for name, key in draft["files"].items():
        raw = boto3.client("s3").get_object(Bucket=bucket_name(), Key=key)["Body"].read()
        tg.send_photo(
            chat,
            raw,
            FORMATS[name] + " · " + STYLES[draft["style"]][0],
            [[button("Download HD PNG", prefix + "hd:" + name)]],
            filename=name + ".png",
        )
    message = draft["message"]
    keys = [
        [dict(text="Share text on WhatsApp", url="https://wa.me/?text=" + quote(message, safe=""))],
        [button("Change design", prefix + "styles"), button("Resize", prefix + "formats")],
        [button("Rewrite", prefix + "regen"), button("Edit wording", prefix + "edit")],
        [button("Language", prefix + "langs"), button("Save campaign", prefix + "save")],
        [button("Change photo", prefix + "products"), button("New campaign", "menu")],
    ]
    tg.send_message(chat, tg.escape(message), keys)


def handle(chat, profile, action, text):
    pk = profile["pk"]
    owner = "CHAT#" + str(chat)

    def ask(cmd, prompt):
        table().put_item(Item=dict(pk=owner, sk="PROMO_INPUT", action=cmd, ttl=int(time.time()) + 600))
        tg.send_message(chat, prompt + "\nSend text or voice within 10 minutes. /cancel to stop.")

    if text or action in ("menu", "card", "history"):
        table().put_item(Item=dict(pk=owner, sk="PROMO_INPUT", ttl=int(time.time()) - 1))
    if action == "menu":
        keys = grid(KINDS, "kind:")
        keys.append([button("Saved campaigns", "history")])
        slot = availability(profile)
        hint = f"\n{slot[1]} slots left for {slot[0]}." if slot and slot[1] <= 3 else ""
        return guide.options(
            chat,
            "<b>Ribbon Studio</b> · What are we sharing?"
            + hint
            + "\nOr say “Make a festive poster for my shop”.",
            keys,
        )
    if action == "history":
        rows = sorted(db.rows(pk, "PROMO#"), key=lambda x: x["created"], reverse=True)[:20]
        return tg.send_message(
            chat,
            "Saved campaigns · Open to refresh prices"
            if rows
            else "No saved campaigns yet. Try /promote.",
            [[button(r["date"] + " · " + r["headline"][:35], "open:" + r["id"])] for r in rows],
        )
    items = [p for p in db.rows(pk, "P#") if p.get("active") and p.get("stock", 1) > 0]
    data = dict(
        kind="shop",
        lang="hi" if profile.get("lang") == "hi" else "en",
        style=DEFAULT_STYLE.get(profile.get("theme"), "sweet"),
        format="square",
    )
    cmd, _, arg = action.partition(":")
    next_step = "render"
    if cmd == "brief" and text:
        data.update(brief=text, infer=True)
    elif cmd == "card":
        data.update(kind="card", format="card")
    elif cmd == "restock":
        data.update(kind="restock", product=arg)
    elif cmd == "kind" and arg in KINDS:
        data["kind"] = arg
        if arg == "card":
            data["format"] = "card"
        elif arg in ("custom", "festival"):
            return ask(
                "describe:" + arg,
                "Which occasion or announcement? Include the product name if relevant.",
            )
        elif arg in ("offer", "launch", "restock"):
            next_step = "products"
        else:
            next_step = "formats"
    elif cmd == "describe" and text and arg in ("festival", "custom"):
        data.update(kind=arg, brief=text, infer=arg == "custom")
        next_step = "formats"
    elif cmd == "open":
        data = db.get(pk, "PROMO#" + arg)
        if not data:
            raise ValueError("Campaign unavailable. Try /campaigns.")
    else:
        data = db.get(owner, "PROMO#" + cmd)
        if not data or data["ttl"] <= time.time() or data["shop"] != pk:
            raise ValueError("Preview expired. Start again with /promote or open /campaigns.")
        op, _, value = arg.partition(":")
        if op == "save" and "message" in data:
            saved = dict(data, pk=pk, sk="PROMO#" + data["id"])
            saved.pop("ttl")
            table().put_item(Item=saved)
            return tg.send_message(chat, "Saved to /campaigns.")
        if op == "hd" and value in data.get("files", {}):
            raw = (
                boto3.client("s3")
                .get_object(Bucket=bucket_name(), Key=data["files"][value])["Body"]
                .read()
            )
            return tg.send_design(chat, raw, value)
        if op == "edit":
            return ask(
                cmd + ":wording",
                "Send a headline, optionally followed by a new caption on the next line. Prices come from your catalog.",
            )
        if op == "wording":
            title, _, caption = text.partition("\n")
            if len(title) > 28 or not safe(title) or (caption and not safe(caption)):
                return ask(
                    cmd + ":wording",
                    "Use a short headline (28 characters) and caption (140), without prices, offers or links.",
                )
            data["headline"] = title
            if caption:
                data["caption"] = caption
        elif op in ("formats", "styles", "langs", "products"):
            next_step = op
        elif op == "product" and any(p["id"] == value for p in items):
            data["product"] = value
            data.pop("headline", None)
            next_step = "formats"
        elif op == "format" and value in FORMATS:
            data["format"] = value
            data["fixedFormat"] = True
            if value != "text":
                next_step = "styles"
        elif op == "style" and value in STYLES:
            data["style"] = value
        elif op == "lang" and value in LANGS:
            data.update(lang=value)
            data.pop("headline", None)
        elif op == "regen":
            data["previous"] = data.pop("headline", "")
        else:
            raise ValueError("This control is unavailable. Try /promote.")
    uid = uuid.uuid4().hex[:12]
    data.update(
        id=uid,
        pk=owner,
        sk="PROMO#" + uid,
        shop=pk,
        ttl=int(time.time()) + 86400,
        created=int(time.time()),
        date=str(today()),
    )
    data.pop("files", None)
    data.pop("message", None)
    if next_step != "render":
        table().put_item(Item=data)
        if next_step == "products":
            choices = {
                p["id"]: p["name"][:40] + " · ₹" + str(effective_price(p))
                for p in items[:40]
                if data["kind"] != "offer" or effective_price(p) < p["price"]
            }
            if not choices:
                raise ValueError("No matching item. Check /stock or confirm a catalog discount first.")
            return guide.options(
                chat, "Which product? Say its name or tap one below.", grid(choices, uid + ":product:")
            )
        if next_step == "formats":
            return guide.options(
                chat,
                "Where will you share it? Say a format, or skip for a square post.",
                grid(FORMATS, uid + ":format:"),
                default=f"promo:{uid}:format:square",
            )
        if next_step == "langs":
            return guide.options(
                chat,
                "Which language? Skip to keep the current one.",
                grid(LANGS, uid + ":lang:"),
                default=f"promo:{uid}:lang:" + data["lang"],
            )
        keys = grid({k: f"{i} · {v[0]}" for i, (k, v) in enumerate(STYLES.items(), 1)}, uid + ":style:")
        guide.options(
            chat, "Which design?", keys, default=f"promo:{uid}:style:" + data["style"], send=False
        )
        return tg.send_photo(
            chat,
            Path(__file__).with_name("styles.jpg").read_bytes(),
            "Which style suits you? Say the number, tap below or skip to use your shop theme. These are example photos.",
            keys,
            filename="styles.jpg",
        )
    tg.send_message(chat, "Preparing your preview…")
    data["message"], data["files"] = campaign(profile, items, data)
    table().put_item(Item=data)
    show(chat, data)


def lambda_handler(event, context):
    profile = db.get("M#" + event["slug"], "PROFILE")
    chat = event["chat"]
    if (
        not profile
        or not profile.get("live")
        or str(profile.get("chatId")) != str(chat)
        or not profile.get("chatId")
    ):
        return
    marker = db.get(f"CHAT#{chat}", "RESTART") or {}
    if marker.get("at", 0) > event.get("started", 0):
        return
    try:
        handle(chat, profile, event["action"], event.get("text", ""))
    except ValueError as exc:
        tg.send_message(chat, tg.escape(str(exc)))
    except Exception as exc:
        logging.warning("Marketing failed: %s", type(exc).__name__)
        tg.send_message(chat, "I couldn't prepare that preview. Try /promote again.")
