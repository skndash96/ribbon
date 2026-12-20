"""Field definitions and turn-by-turn collection for maker drafts."""

import re
import time
from datetime import date
from common import pictures, tg
from common.aws import table
from common.catalog import changed

# field: (question, suggested replies). Blank values are never written as guesses.
FIELDS = {
    "price": ("What should I charge, in whole rupees?", []),
    "unit": (
        "What does that price buy? For example, one piece, 500 g, or a box of six.",
        ["Each", "500 g", "1 kg"],
    ),
    "photo": (
        "What should customers see? Send your own photo here, or choose below.",
        ["Sample image", "No image"],
    ),
    "stock": ("How many can you sell before you run out? Skip if you make these to order.", []),
    "desc": ("How would you describe it to a customer? A short sentence is plenty.", []),
    "sizes": ("Any other sizes at the same price? Separate them with commas.", []),
    "discountPct": (
        "Would you like a discount? Send a percentage, or skip for regular price.",
        ["10%", "20%"],
    ),
    "discountUntil": ("When should the offer end? Send YYYY-MM-DD, or skip for no end date.", []),
    "leadDays": ("How many days’ notice do you need before delivery?", ["0", "1", "2"]),
    "dailyCapacity": (
        "Across the whole shop, how many units can you deliver in one day?",
        ["5", "10", "20"],
    ),
    "advancePercent": ("How much should customers pay up front?", ["25%", "50%", "100%"]),
    "deliveryArea": ("Where do you deliver? Customers will see this on the shop.", []),
    "closedDates": ("Any dates you can’t deliver? Send YYYY-MM-DD dates separated by commas.", []),
    "cutoffDate": (
        "When should orders close? Use YYYY-MM-DD. Orders stop at the start of that day.",
        [],
    ),
}
RULE_FIELDS = (
    "leadDays",
    "dailyCapacity",
    "advancePercent",
    "deliveryArea",
    "closedDates",
    "cutoffDate",
)
OPTIONAL = ("unit", "photo", "stock", "desc", "sizes", "discountPct", "discountUntil")
SKIP = re.compile(
    r"^(?:skip(?: it| this| for now)?|leave (?:it )?(?:blank|empty)|keep (?:it|default)|default|no thanks|छोड़ दो|रहने दो)[.! ]*$",
    re.I,
)
DEFAULT = re.compile(
    r"^(?:use (?:the )?defaults?|skip (?:all|the rest)|review|looks good|keep the rest|बाकी छोड़ दो)[.! ]*$",
    re.I,
)


def options(chat, question, keys, *, default=None, send=True):
    """Expose the same safe menu to a tap, a typed label or a spoken answer."""
    choices = [b for row in keys for b in row if b.get("callback_data")]
    if choices:
        table().put_item(
            Item=dict(
                pk=f"CHAT#{chat}",
                sk="OPTIONS",
                prompt=question,
                choices=choices,
                default=default,
                ttl=int(time.time()) + 600,
            )
        )
    if send:
        tg.send_message(chat, question, keys)


def selection(state, text):
    """Match actual choices, never synthesize action IDs from chat text."""

    def norm(v):
        return re.sub(r"\s+", " ", re.sub(r"[^\w\u0900-\u097f]+", " ", v.casefold())).strip()

    if DEFAULT.fullmatch(text) or SKIP.fullmatch(text):
        return state.get("default")
    query = norm(text)
    if not query:
        return None
    matches = []
    for item in state["choices"]:
        label = norm(item["text"])
        if query == label:
            return item["callback_data"]
        if len(query) > 2 and (
            " " + query + " " in " " + label + " " or " " + label + " " in " " + query + " "
        ):
            matches.append(item["callback_data"])
    if query.isdigit() and 0 < int(query) <= len(state["choices"]):
        return state["choices"][int(query) - 1]["callback_data"]
    if len(matches) == 1:
        return matches[0]


def control(chat, question, choices, prefix, *, optional=True, review=False):
    """Same affordances for every prompt: reply, choose, decline or cancel."""
    keys = [dict(text=label, callback_data=prefix + value) for label, value in choices]
    rows = [keys[i : i + 2] for i in range(0, len(keys), 2)]
    tail = []
    if optional:
        tail.append(dict(text="Skip", callback_data=prefix + "skip"))
    if review:
        tail.append(dict(text="Review defaults", callback_data=prefix + "defaults"))
    tail.append(dict(text="Cancel", callback_data=prefix + "cancel"))
    tg.send_message(chat, question, rows + [tail])


def missing(d, full=False):
    fields = []
    for key, pair in d["changes"].items():
        p = pair["after"]
        if not p or pair["before"]:
            continue
        for name in OPTIONAL:
            if [key, name] in d.get("answered", []):
                continue
            if not full and name not in ("unit", "photo"):
                continue
            if name == "photo" and (p.get("photoKey") or p.get("placeholder")):
                continue
            if name == "discountPct" and p.get("salePrice"):
                continue
            if name == "discountUntil" and not (p.get("discountPct") or p.get("salePrice")):
                continue
            if name == "unit" and (p["unit"] != "each" or key in d.get("units", [])):
                continue
            if name != "unit" and p.get(name) not in (None, "", []):
                continue
            fields.append([key, name])
    if full and not d["oldRules"]:
        fields.extend(["shop", f] for f in RULE_FIELDS if f not in d.get("providedRules", []))
    return fields


def ask(chat, d):
    from common import desk

    if not d.get("questions"):
        if not d["changes"] and all(d["rules"].get(k) == d["oldRules"].get(k) for k in RULE_FIELDS):
            table().delete_item(Key=dict(pk=f"CHAT#{chat}", sk="DRAFT"))
            return tg.send_message(chat, "Your ordering rules are unchanged.")
        return desk.review(chat, d)
    key, field = d["questions"][0]
    product = d["changes"][key]["after"] if key != "shop" else None
    title = f"{tg.escape(product['name'])} · ₹{product['price']}" if product else "Shop settings"
    question, options = FIELDS[field]
    if field == "photo":
        question += " I’ll label sample photos so customers know they’re examples."
    if field == "unit":
        question += " Skip to use ‘each’."
    if not product:
        current = d["rules"].get(field)
        question += f"\nSkip to keep: {tg.escape(current if current not in (None, []) else 'not set')}."
    desk.save(chat, d, "collect")
    control(
        chat,
        f"<b>{title}</b>\n{question}",
        [(v, "opt" + str(i)) for i, v in enumerate(options)],
        f"c:{d['token']}:",
        review=True,
    )


def rules(chat, profile):
    from common import db
    from common.catalog import DEFAULTS

    old = db.get(profile["pk"], "RULES") or {}
    current = {**DEFAULTS, **{k: v for k, v in old.items() if k in RULE_FIELDS}}
    ask(
        chat,
        dict(
            changes={},
            rules=current,
            oldRules=old,
            new=False,
            danger=False,
            questions=[["shop", k] for k in RULE_FIELDS],
        ),
    )


def parse(field, text):
    text = text.strip()
    if field == "photo":
        if re.search(r"no (?:image|photo)|without|none|blank|empty|नहीं", text, re.I):
            return "none"
        if re.search(r"sample|placeholder|choose|your choice|pick|suggest|example|नमूना", text, re.I):
            return "sample"
        raise ValueError("Send a photo or choose Sample image or No image.")
    if field in ("price", "stock", "discountPct", "leadDays", "dailyCapacity", "advancePercent"):
        nums = re.findall(r"\d+", text.replace(",", ""))
        if len(nums) != 1 or re.search(r"[-−]\s*\d|\d\.\d", text):
            raise ValueError("Please give me one whole number.")
        n = int(nums[0])
        low = 0 if field in ("stock", "leadDays") else 1
        high = {"leadDays": 365, "discountPct": 99, "advancePercent": 100}.get(field, 1000000)
        if not low <= n <= high:
            raise ValueError(f"Choose a number from {low} to {high}.")
        return n
    if field in ("closedDates", "cutoffDate", "discountUntil"):
        try:
            dates = [date.fromisoformat(t.strip()).isoformat() for t in text.split(",")]
        except ValueError:
            raise ValueError("Please use YYYY-MM-DD, for example 2027-01-25.")
        if field == "closedDates" and len(dates) <= 60:
            return dates
        if len(dates) != 1:
            raise ValueError("Send one date.")
        return dates[0]
    if field == "sizes":
        sizes = [s.strip() for s in text.split(",")]
        if len(sizes) > 20 or not all(0 < len(s) <= 35 for s in sizes):
            raise ValueError("Use short size names separated by commas.")
        return sizes
    if (
        not text
        or not text.isprintable()
        or len(text) > {"desc": 240, "unit": 35, "deliveryArea": 140}[field]
    ):
        raise ValueError("Please send a shorter, single-line answer.")
    return text


def update(d, key, field, value):
    if field in RULE_FIELDS:
        d["rules"][field] = value
        return
    p = d["changes"][key]["after"]
    if field == "photo":
        p.pop("photoKey", None)
        p["placeholder"] = pictures.sample(p["name"]) if value == "sample" else "none"
    elif field == "discountPct":
        d["changes"][key]["after"] = changed(p, dict(action="set_discount", discountPct=value))
    elif field == "discountUntil" and not (p.get("discountPct") or p.get("salePrice")):
        raise ValueError("What percentage discount should I use first?")
    elif field == "price" and p.get("salePrice", 0) >= value:
        raise ValueError("The regular price needs to be higher than the offer price.")
    else:
        p[field] = value


def advance(chat, d, text="", photo=None):
    key, field = d["questions"][0]
    if DEFAULT.fullmatch(text):
        d["questions"] = []
        return ask(chat, d)
    if photo:
        if key == "shop":
            return ask(chat, d)
        p = d["changes"][key]["after"]
        p["photoKey"] = photo
        p.pop("placeholder", None)
        d["questions"] = [q for q in d["questions"] if q != [key, "photo"]]
        return ask(chat, d)
    if not SKIP.fullmatch(text):
        try:
            update(d, key, field, parse(field, text))
        except ValueError as exc:
            tg.send_message(chat, tg.escape(str(exc)))
            return ask(chat, d)
        if field == "discountPct" and [key, "discountUntil"] not in d["questions"]:
            d["questions"].insert(1, [key, "discountUntil"])
    elif field == "photo" and not d["changes"][key]["after"].get("photoKey"):
        d["changes"][key]["after"].setdefault("placeholder", "none")
    d.setdefault("answered", []).append(d["questions"].pop(0))
    return ask(chat, d)
