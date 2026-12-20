"""Optional maker setup and settings, always scoped to an enrolled chat."""

import time
import re
from common import tg, guide
from common.aws import table
from common.orders import phone
from common.catalog import THEMES

AVATARS = {
    "baker": "👩🏽‍🍳 Baker",
    "chef": "👨🏽‍🍳 Chef",
    "knitter": "🧶 Knitter",
    "gardener": "🌱 Gardener",
    "designer": "🧵 Designer",
    "artist": "🎨 Artist",
    "florist": "💐 Florist",
    "maker": "😊 Maker",
    "emoji": "Use shop emoji",
}
FULFILMENT = {
    "made": "Made to order",
    "stock": "Ready stock",
    "supplier": "Supplier ships",
    "mixed": "Mixed",
}
UPI = {"personal": "Personal UPI", "merchant": "Merchant UPI", "unknown": "Not sure"}
CHANNELS = {"calls": "Calls", "whatsapp": "WhatsApp", "both": "Both", "private": "Keep private"}
STEPS = ["fulfilment", "avatar", "greeting", "welcome", "theme", "payee", "contact"]
MENU = {
    "avatar": "Portrait",
    "welcome": "Welcome audio",
    "greeting": "Greeting",
    "contact": "Contact preferences",
    "upi": "Payment settings",
    "payee": "Bank payee name",
    "fulfilment": "Fulfilment",
    "theme": "Shop theme",
    "lang": "Language",
    "rules": "Order rules",
}


def buttons(prefix, choices):
    keys = [dict(text=label, callback_data=prefix + key) for key, label in choices.items()]
    return [keys[i : i + 2] for i in range(0, len(keys), 2)]


def change(profile, **values):
    """Only internal callers choose the allowed attribute names."""
    table().update_item(
        Key=dict(pk=profile["pk"], sk="PROFILE"),
        ConditionExpression="attribute_exists(pk)",
        UpdateExpression="SET " + ", ".join(f"#k{i}=:v{i}" for i in range(len(values))),
        ExpressionAttributeNames={f"#k{i}": k for i, k in enumerate(values)},
        ExpressionAttributeValues={f":v{i}": v for i, v in enumerate(values.values())},
    )


def clear(chat):
    table().delete_item(Key=dict(pk=f"CHAT#{chat}", sk="SETUP"))


def screen(chat, key="menu", wizard=False, extra=""):
    """No mandatory wizard: every optional step can be skipped."""
    if key == "menu":
        clear(chat)
        return guide.options(
            chat,
            "What would you like to change? Say the setting or tap it below.",
            buttons("cfg:open:", MENU),
        )
    if key == "rules":
        clear(chat)
        return tg.send_message(
            chat,
            "Tell me the changes by voice or text, e.g. “Set daily capacity to 12 and advance to 50%”.",
        )
    if key == "done":
        clear(chat)
        return tg.send_message(
            chat, "✨ All set! Send a product photo with its name and price. /settings to make changes."
        )
    choices = {
        "fulfilment": ("How do you fulfil orders? Supplier shipping uses manual tracking.", FULFILMENT),
        "avatar": ("Choose your shop portrait or send your own photo.", AVATARS),
        "welcome": ("Send a short voice greeting for your customers.", {}),
        "payee": (
            "Optional: send the payee name shown by your bank. Customers will see it at checkout.",
            {},
        ),
        "greeting": ("Type a short greeting for your storefront.", {}),
        "contact": (
            "Which contact buttons should customers see? Your business number will be public if enabled.",
            CHANNELS,
        ),
        "number": (
            "Send the Indian business mobile number to publish. Only share a number you control.",
            {},
        ),
        "upi": ("Choose your UPI account type.", UPI),
        "vpa": ("Send your UPI ID, never a PIN or OTP. This applies to future orders.", {}),
        "theme": ("Store theme", {k: k.replace("-", " ").title() for k in THEMES}),
        "lang": (
            "Choose a language",
            dict(en="English", hi="हिन्दी", ta="தமிழ்", te="తెలుగు", mr="मराठी", bn="বাংলা"),
        ),
    }
    if key not in choices:
        return
    prompt, opts = choices[key]
    table().put_item(
        Item=dict(
            pk=f"CHAT#{chat}",
            sk="SETUP",
            stage="config",
            field=key,
            wizard=wizard,
            extra=extra,
            ttl=int(time.time()) + 600,
        )
    )
    kb = buttons("cfg:" + key + ":", opts)
    kb.append([dict(text="Skip" if wizard else "Cancel", callback_data=f"cfg:{key}:skip")])
    if wizard:
        kb[-1].append(dict(text="Finish setup", callback_data=f"cfg:{key}:done"))
    tg.send_message(chat, prompt, kb)


def advance(chat, state):
    if state["wizard"]:
        key = state["field"]
        i = STEPS.index(key) + 1 if key in STEPS else len(STEPS)
        return screen(chat, STEPS[i] if i < len(STEPS) else "done", True)
    clear(chat)
    tg.send_message(chat, "All set. What would you like to do next?")


def typed_choice(chat, profile, state, text):
    """Accept the equivalent of a visible button without requiring a tap."""
    field = state["field"]
    choices = {
        "avatar": AVATARS,
        "fulfilment": FULFILMENT,
        "contact": CHANNELS,
        "upi": UPI,
        "theme": {k: k.replace("-", " ") for k in THEMES},
        "lang": dict(en="English", hi="Hindi", ta="Tamil", te="Telugu", mr="Marathi", bn="Bengali"),
    }.get(field, {})
    answers = [
        k
        for k, v in choices.items()
        if text.casefold() in (k, v.casefold())
        or re.fullmatch(
            r"(?:use |choose |i want |i prefer )?" + re.escape(k) + r"(?: please)?[.!]?", text.casefold()
        )
    ]
    if len(answers) != 1:
        return False
    callback(chat, profile, state, f"cfg:{field}:{answers[0]}")
    return True


def callback(chat, profile, state, data):
    _, field, choice = data.split(":")
    if field == "open":
        if choice == "rules":
            clear(chat)
            return guide.rules(chat, profile)
        return screen(chat, choice)
    if not state or state.get("field") != field:
        return tg.send_message(chat, "That selection expired. Open /settings.")
    if choice == "done":
        return screen(chat, "done")
    if choice == "skip":
        return advance(chat, state)
    if field == "contact" and choice in CHANNELS:
        if choice != "private":
            return screen(chat, "number", state["wizard"], choice)
        change(profile, allowCalls=False, allowWhatsApp=False, contactPhone="")
    elif field == "upi" and choice in UPI:
        return screen(chat, "vpa", False, choice)
    elif field == "avatar" and choice in AVATARS:
        change(profile, avatarId=choice, avatarKey="")
    elif field == "fulfilment" and choice in FULFILMENT:
        change(profile, fulfilmentType=choice)
    elif field == "theme" and choice in THEMES:
        change(profile, theme=choice)
    elif field == "lang" and choice in ("en", "hi", "ta", "mr", "bn", "te"):
        change(profile, lang=choice)
    else:
        return
    advance(chat, state)


def input_message(chat, profile, state, message, save_media, upi_regex):
    field = state["field"]
    value = message.get("text", "").strip()
    if field == "number" and phone(value):
        channel = state["extra"]
        change(
            profile,
            contactPhone=phone(value),
            allowCalls=channel in ("calls", "both"),
            allowWhatsApp=channel in ("whatsapp", "both"),
        )
    elif field == "vpa" and upi_regex.fullmatch(value):
        change(profile, upiType=state["extra"], upiVpa=value, payeeName="")
        return screen(chat, "payee")
    elif (
        field in ("payee", "greeting")
        and 0 < len(value) <= (80 if field == "payee" else 150)
        and value.isprintable()
    ):
        change(profile, **{("payeeName" if field == "payee" else field): value})
    elif field == "avatar" and message.get("photo"):
        key = save_media(chat, profile, "avatars", message["photo"][-1]["file_id"], "image/jpeg")
        change(profile, avatarKey=key, avatarId="photo")
    elif field == "welcome" and message.get("voice") and message["voice"].get("duration", 0) <= 60:
        key = save_media(chat, profile, "welcome", message["voice"]["file_id"], "audio/ogg")
        change(profile, welcomeVoiceKey=key)
    else:
        return tg.send_message(chat, "Use the buttons above, send the requested value, or /cancel.")
    advance(chat, state)
