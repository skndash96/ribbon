"""Shared order presentation, timestamps and contact permissions."""

import re
from datetime import datetime, timezone
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
CONFIRMED = {"PAID", "PREPARING", "READY_FOR_PICKUP", "OUT_FOR_DELIVERY", "COMPLETED"}
PENDING = {"AWAITING_PROOF", "ANALYZING", "AWAITING_MAKER"}


def now():
    return datetime.now(timezone.utc).isoformat()


def ref(order):
    return "RB-" + order["orderId"][:8].upper()


def received(order):
    return order.get("amountReceived", order["expectedPay"] if order["status"] in CONFIRMED else 0)


def phone(value):
    digits = re.sub(r"[\s()+-]", "", value)
    return "91" + digits[-10:] if re.fullmatch(r"(?:91)?[6-9][0-9]{9}", digits) else ""


def tracking(value):
    value = re.sub(r"[\x00-\x1f\x7f]", "", value).strip()[:300]
    try:
        parsed = urlsplit(value)
        valid = (
            value.startswith("https://")
            and parsed.hostname
            and not parsed.username
            and not re.search(r"[\s\\]", value)
            and (parsed.port or 443) > 0
        )
    except ValueError:
        valid = False
    return dict(value=value, type="link" if valid else "text", updatedAt=now())


def public_maker(profile):
    """The contact number is private unless an individual channel is enabled."""
    data = {
        k: profile[k] for k in ("avatarId", "greeting", "fulfilmentType", "upiType") if profile.get(k)
    }
    number = phone(profile.get("contactPhone", ""))
    if number:
        if profile.get("allowCalls"):
            data["callNumber"] = number
        if profile.get("allowWhatsApp"):
            data["whatsappNumber"] = number
    return data
