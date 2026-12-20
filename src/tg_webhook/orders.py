"""Maker controls, revenue, inventory dashboard and CSV exports."""

import csv
import io
import json
import re
import time
from collections import Counter
from datetime import datetime, timedelta

import boto3
from botocore.exceptions import ClientError

from common import db, tg
from common.aws import table
from common.catalog import today, DEFAULTS
from common.orders import IST, CONFIRMED, PENDING, received, ref, tracking
from order_flow import cards
from order_flow.finalize import transition


def button(text, action):
    return dict(text=text, callback_data="dash:" + action)


def all_orders(profile):
    return sorted(db.rows(profile["pk"], "O#"), key=lambda o: o["createdAt"], reverse=True)


def summary(chat, profile):
    orders = all_orders(profile)
    counts = Counter(o["status"] for o in orders)
    pending = [o for o in orders if o["status"] in PENDING]
    paid = [o for o in orders if o["status"] in CONFIRMED]
    live = paid + pending
    lines = [
        f"📊 <b>{tg.escape(profile['name'])}</b> · {today()}",
        f"{len(orders)} orders · Active value ₹{sum(o['total'] for o in live)}",
        f"Received ₹{sum(received(o) for o in paid)}",
        f"Pending advances ₹{sum(o['expectedPay'] for o in pending)}",
        f"Outstanding balances ₹{sum(o['total'] - received(o) for o in paid)}",
        "",
    ]
    lines.extend(f"{s.replace('_', ' ').title()}: {n}" for s, n in sorted(counts.items()))
    lines.append("\n📅 <b>Delivery slots left</b>")
    rules = {**DEFAULTS, **(db.get(profile["pk"], "RULES") or {})}
    day = today() + timedelta(days=rules["leadDays"])
    used = {r["sk"][4:]: r["used"] for r in db.rows(profile["pk"], "CAP#")}
    capacity = rules["dailyCapacity"]
    shown = 0
    if rules.get("cutoffDate") and str(today()) >= rules["cutoffDate"]:
        lines.append("Past order cutoff")
    else:
        while shown < 7:
            if str(day) not in rules["closedDates"]:
                left = max(0, capacity - used.get(str(day), 0))
                bars = round(8 * left / capacity)
                lines.append(f"{day:%d %b}  {'▰' * bars}{'▱' * (8 - bars)}  {left}/{capacity}")
                shown += 1
            day += timedelta(days=1)
    low = [
        f"{tg.escape(p['name'])} · {p['stock']}"
        for p in db.rows(profile["pk"], "P#")
        if p.get("stock", 4) <= 3
    ]
    if low:
        lines += ["\n⚠️ Low stock", *low[:6]]
        if len(low) > 6:
            lines.append("See /stock for more")
    keys = [
        [button(f"Review payments ({counts['AWAITING_MAKER']})", "review:0")],
        [button("Today's deliveries", "today:0"), button("All orders", "all:0")],
        [button("Export CSV", "csv"), button("Refresh", "summary")],
    ]
    tg.send_message(chat, "\n".join(lines), keys)


def listing(chat, profile, kind, page):
    records = all_orders(profile)
    if kind == "today":
        records = [
            o
            for o in records
            if o["deliveryDate"] == str(today()) and o["status"] in CONFIRMED - {"COMPLETED"}
        ]
    elif kind == "review":
        records = [o for o in records if o["status"] == "AWAITING_MAKER"]
    keys = [
        [
            dict(
                text=f"{ref(o)} · {o['status'].replace('_', ' ')} · ₹{o['total']}",
                callback_data="ord:" + o["orderId"] + ":open",
            )
        ]
        for o in records[page : page + 8]
    ]
    if page + 8 < len(records):
        keys.append([button("Next →", f"{kind}:{page + 8}")])
    keys.append([button("Export CSV", "csv"), button("Summary", "summary")])
    tg.send_message(chat, f"{len(records)} orders · Choose an order for actions", keys)


def export(chat, profile, days):
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(
        [
            "Order",
            "Placed IST",
            "Customer",
            "Items",
            "Total INR",
            "Received INR",
            "Balance INR",
            "Payment",
            "Delivery date",
            "Status",
            "Tracking",
        ]
    )
    for o in all_orders(profile):
        day = datetime.fromisoformat(o["createdAt"]).astimezone(IST).date()
        if days and (today() - day).days >= days:
            continue
        paid = received(o)
        payment = o.get("paymentStatus", "PENDING")
        if o["status"] in ("EXPIRED", "REJECTED"):
            payment = o["status"]
        elif o["status"] in CONFIRMED:
            payment = "PAID" if paid == o["total"] else "PARTIALLY_PAID"
        row = [
            ref(o),
            day,
            o["customer"]["name"],
            "; ".join(f"{p['qty']} x {p['name']}" for p in o["items"]),
            o["total"],
            paid,
            0 if o["status"] in ("EXPIRED", "REJECTED") else o["total"] - paid,
            payment,
            o["deliveryDate"],
            o["status"],
            o.get("tracking", {}).get("value", ""),
        ]
        writer.writerow(
            [
                "'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v
                for v in row
            ]
        )
    tg.send_csv(chat, out.getvalue().encode("utf-8-sig"), f"ribbon-{today()}.csv")


def dashboard(chat, p, data):
    if data == "dash:summary":
        return summary(chat, p)
    if data == "dash:csv":
        return tg.send_message(
            chat,
            "Export orders placed in…",
            [
                [button("Today", "export:1"), button("7 days", "export:7")],
                [button("30 days", "export:30"), button("All orders", "export:0")],
            ],
        )
    match = re.fullmatch(r"dash:(review|today|all|export):(\d{1,6})", data)
    if match:
        if match[1] == "export":
            return export(chat, p, int(match[2]))
        listing(chat, p, match[1], int(match[2]))


def complete(token, payload):
    try:
        boto3.client("stepfunctions").send_task_success(taskToken=token, output=json.dumps(payload))
    except ClientError as e:
        if e.response["Error"]["Code"] not in ("TaskTimedOut", "InvalidToken", "TaskDoesNotExist"):
            raise


def callback(chat, profile, data):
    """Use only the authenticated chat's partition, never a slug from callback data."""
    match = re.fullmatch(r"(?:ord|bank):([0-9a-f]{32}):([a-z]+)", data)
    if not match:
        return
    oid, cmd = match.groups()
    pk = profile["pk"]
    key = dict(pk=pk, sk="O#" + oid)
    order = db.get(**key)
    if not order:
        return
    status = order["status"]
    if cmd == "open":
        return cards.notify(
            profile, order, fresh=True, photo=status == "AWAITING_MAKER" and bool(order.get("proofKey"))
        )
    if cmd == "proof" and order.get("proofKey"):
        try:
            return tg.send_photo(chat, cards.image(order), ref(order) + " · Verify in your bank.")
        except Exception:
            return tg.send_message(chat, "Screenshot unavailable. Check the bank before confirming.")
    if status == "AWAITING_MAKER" and cmd in ("ok", "no"):
        if order.get("reviewToken"):
            return complete(
                order["reviewToken"], dict(decision="paid" if cmd == "ok" else "not_received")
            )
        # Orders submitted before the workflow upgrade have no callback token.
        transition(order, status, "PAID" if cmd == "ok" else "REJECTED")
    elif status not in CONFIRMED:
        return
    elif cmd == "address":
        return tg.send_message(chat, "<pre>" + tg.escape(cards.details(order)) + "</pre>")
    elif cmd == "track":
        table().put_item(
            Item=dict(
                pk=f"CHAT#{chat}", sk="PENDING", kind="tracking", orderId=oid, ttl=int(time.time()) + 600
            )
        )
        return tg.send_message(
            chat, f"{ref(order)} · Send a tracking ID or HTTPS link within 10 minutes. /cancel to skip."
        )
    elif cmd == "balance" and received(order) < order["total"]:
        table().update_item(
            Key=key,
            UpdateExpression="SET amountReceived=:t, paymentStatus=:s",
            ExpressionAttributeValues={":t": order["total"], ":s": "PAID"},
        )
    elif cmd == "prep" and status == "PAID":
        transition(order, status, "PREPARING")
    elif cmd in ("pickup", "ship") and status in ("PAID", "PREPARING"):
        target = "READY_FOR_PICKUP" if cmd == "pickup" else "OUT_FOR_DELIVERY"
        if order.get("dispatchToken"):
            return complete(order["dispatchToken"], dict(status=target))
        if order.get("precheck"):
            return tg.send_message(chat, "Dispatch controls are starting. Try again in a moment.")
        transition(order, status, target)
    elif cmd == "finish" and status in ("READY_FOR_PICKUP", "OUT_FOR_DELIVERY"):
        transition(order, status, "COMPLETED")
    else:
        return
    cards.notify(profile, db.get(**key))


def add_tracking(chat, profile, pending, text):
    info = tracking(text)
    if not info["value"]:
        return tg.send_message(chat, "Please send a tracking ID or HTTPS link.")
    key = dict(pk=profile["pk"], sk="O#" + pending["orderId"])
    db.transact(
        [
            db.op("Update", key, "attribute_exists(pk)", {":t": info}, "SET tracking=:t"),
            db.op(
                "Delete",
                dict(pk=pending["pk"], sk="PENDING"),
                "orderId=:id",
                {":id": pending["orderId"]},
            ),
        ]
    )
    order = db.get(**key)
    tg.send_message(chat, "Tracking saved · " + tg.escape(cards.status_link(profile, order)))
    cards.notify(profile, order)
