"""Interactive Telegram order cards. All action resolution is scoped to the maker."""

import logging
from urllib.parse import quote
import boto3
from common import tg
from common.aws import bucket_name, get_param_or_default, table
from common.orders import received, ref, phone, CONFIRMED


def status_link(profile, order):
    site = get_param_or_default("/ribbon/web_url", "https://ribbon.example.com")
    return f"{site.rstrip('/')}/status.html?slug={profile['slug']}&id={order['orderId']}"


def customer_link(profile, order):
    customer = order["customer"]
    message = (
        f"Hi {customer['name']}! {profile['name']} here. Order {ref(order)} for "
        f"{order['deliveryDate']}: {status_link(profile, order)}"
    )
    return f"https://wa.me/{phone(customer['phone'])}?text={quote(message, safe='')}"


def details(order):
    c = order["customer"]
    return "\n".join(
        [ref(order), c["name"], c["phone"], c["address"], order["deliveryDate"]]
        + [f"{i['qty']} × {i['name']}" for i in order["items"]]
    )


def card(profile, order):
    status = order["status"]

    def btn(label, action):
        return dict(text=label, callback_data=f"ord:{order['orderId']}:{action}")

    lines = [
        f"<b>{ref(order)} · {status.replace('_', ' ').title()}</b>",
        f"{tg.escape(order['customer']['name'])} · {order['deliveryDate']}",
        tg.escape(", ".join(f"{i['qty']} × {i['name']}" for i in order["items"])[:170]),
        f"Total ₹{order['total']} · Advance ₹{order['expectedPay']}",
    ]
    buttons = []
    if status == "AWAITING_MAKER":
        report = order.get("precheck", dict(color="AMBER", checks=[]))
        lines.append(
            {"GREEN": "🟢", "RED": "🔴", "AMBER": "🟠"}[report["color"]]
            + " "
            + report["color"]
            + " pre-check"
        )
        for c in report["checks"]:
            lines.append(
                {"ok": "✅", "warn": "⚠️", "fail": "❌"}[c["level"]] + " " + tg.escape(c["reason"])
            )
        if report.get("utr"):
            lines.append("UTR: <code>" + tg.escape(report["utr"]) + "</code>")
        lines.append("<b>Check your bank first. A screenshot is not proof.</b>")
        buttons.append([btn("✅ Money received", "ok"), btn("Not received", "no")])
        if order.get("proofKey"):
            buttons.append([btn("View screenshot", "proof")])
    if status in CONFIRMED:
        paid = received(order)
        lines.append(f"Received ₹{paid} · Balance ₹{order['total'] - paid}")
        if status == "PAID":
            buttons.append([btn("Start preparing", "prep")])
        if status in ("PAID", "PREPARING"):
            buttons.append([btn("Ready for pickup", "pickup"), btn("Out for delivery", "dispatch")])
        elif status != "COMPLETED":
            buttons.append(
                [btn("Mark delivered" if status == "OUT_FOR_DELIVERY" else "Mark collected", "finish")]
            )
        if order.get("tracking"):
            lines.append("Tracking: " + tg.escape(order["tracking"]["value"][:100]))
        buttons.append([btn("📍 Add / update tracking", "track"), btn("Copy address", "address")])
        if paid < order["total"]:
            buttons.append([btn(f"Mark ₹{order['total'] - paid} balance received", "balance")])
    buttons.append(
        [
            dict(text="💬 WhatsApp customer", url=customer_link(profile, order)),
            dict(text="Order page", url=status_link(profile, order)),
        ]
    )
    return "\n".join(lines), buttons


def image(order):
    return (
        boto3.client("s3")
        .get_object(Bucket=bucket_name(), Key=order["proofKey"], IfMatch=order["proofETag"])["Body"]
        .read()
    )


def notify(profile, order, *, photo=False, fresh=False):
    """Edit the last card when possible, with a resend path through /orders."""
    chat = profile.get("chatId")
    if not chat:
        return
    text, keys = card(profile, order)
    mid = order.get("telegramMessageId")
    try:
        if not fresh and mid and not photo:
            edit = tg.edit_caption if order.get("photoCard") else tg.edit_message_text
            try:
                edit(chat, mid, text, keys)
                return
            except Exception:
                pass
        result = None
        if photo:
            try:
                result = tg.send_photo(chat, image(order), text, keys)
            except Exception:
                logging.warning("Payment image unavailable for Telegram")
        sent_photo = bool(result)
        if not result:
            result = tg.send_message(chat, text, keys)
        table().update_item(
            Key=dict(pk=order["pk"], sk=order["sk"]),
            UpdateExpression="SET telegramMessageId=:id, photoCard=:photo",
            ConditionExpression="attribute_exists(pk)",
            ExpressionAttributeValues={":id": result["message_id"], ":photo": sent_photo},
        )
        if photo and mid and not order.get("photoCard"):
            tg.edit_message_text(
                chat, mid, f"{ref(order)} · Screenshot submitted. See review card below."
            )
    except Exception as e:
        logging.warning("Telegram notification unavailable (%s)", type(e).__name__)
