"""Shared shop rules, product resolution and catalog transformations."""

import re
import unicodedata
from datetime import date, datetime
from difflib import SequenceMatcher
from zoneinfo import ZoneInfo

THEMES = ["bakery-warm", "festive-berry", "botanical-green", "craft-pastel"]
DEFAULTS = dict(leadDays=0, dailyCapacity=20, advancePercent=100, closedDates=[])
DISCOUNT = ("discountPct", "salePrice", "discountUntil")


def today():
    """Use the maker's calendar, independent of Lambda's UTC timezone."""
    return datetime.now(ZoneInfo("Asia/Kolkata")).date()


def effective_price(product, day=None):
    """Keep storefront and order prices identical; round fractional rupees up."""
    price = product["price"]
    if product.get("discountUntil") and date.fromisoformat(product["discountUntil"]) < (day or today()):
        return price
    if "salePrice" in product:
        return min(price, product["salePrice"])
    return (price * (100 - product.get("discountPct", 0)) + 99) // 100


def normalize(name):
    """Normalize common Hindi/Hinglish product spellings before matching."""
    name = unicodedata.normalize("NFKC", name).casefold()
    for alias, canonical in {
        "चॉकलेट": "chocolate",
        "चॉकलेट्स": "chocolate",
        "चाकलेट": "chocolate",
        "केक": "cake",
        "कुकीज़": "cookies",
        "कुकीज": "cookies",
        "प्लम": "plum",
        "choclate": "chocolate",
        "chocolat": "chocolate",
    }.items():
        name = name.replace(alias, canonical)
    return " ".join(re.sub(r"[-_.,/]+", " ", name).split())


def candidates(target, products):
    """Only return catalog items, never an id supplied by a model."""
    query = normalize(target)
    exact = [p for p in products if normalize(p["name"]) == query]
    if exact:
        return exact
    partial = [p for p in products if query and query in normalize(p["name"])]
    if partial:
        return partial
    scores = [(SequenceMatcher(None, query, normalize(p["name"])).ratio(), p) for p in products]
    best = max((s for s, _ in scores), default=0)
    return [p for s, p in scores if s >= max(0.78, best - 0.08)]


def changed(product, action):
    """Apply one validated action to a copy for before/after review."""
    p = product.copy()
    kind = action["action"]
    if kind == "set_stock":
        p["stock"] = action["stock"]
    elif kind == "add_stock":
        if "stock" not in p or not 0 <= p["stock"] + action["delta"] <= 1000000:
            raise ValueError("Set a finite, non-negative stock first.")
        p["stock"] += action["delta"]
    elif kind == "set_price":
        p["price"] = action["price"]
    elif kind in ("set_discount", "clear_discount"):
        for key in DISCOUNT:
            p.pop(key, None)
        if kind == "set_discount":
            if ("salePrice" in action) == ("discountPct" in action):
                raise ValueError("Specify one discount or sale price.")
            p.update({k: action[k] for k in DISCOUNT if k in action})
    elif kind in ("enable", "disable"):
        p["active"] = kind == "enable"
    elif kind == "rename":
        p["name"] = action["newName"].strip()
    elif kind == "delete":
        return None
    else:
        raise ValueError("Unsupported catalog action.")
    if p.get("salePrice", 0) >= p["price"]:
        raise ValueError("Sale price must be lower than the regular price.")
    return p
