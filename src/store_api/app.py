"""Public mobile shop, atomic reservations and private payment uploads."""

import base64
import hashlib
import json
import logging
import os
import random
import re
import time
from collections import Counter
from datetime import datetime, timezone, timedelta
from urllib.parse import urlencode
from uuid import uuid4

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from common import db
from common.pictures import SAMPLES
from common.aws import bucket_name
from common.orders import ref, received, public_maker, tracking
from common.catalog import DEFAULTS, effective_price, today


class Problem(Exception):
    """Safe HTTP errors only."""

    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


def dates(rules):
    """Return the next fourteen calendar choices in IST, excluding closures."""
    day = today()
    if rules.get("cutoffDate") and day.isoformat() >= rules["cutoffDate"]:
        return []
    day += timedelta(days=rules["leadDays"])
    result = []
    while len(result) < 14:
        if str(day) not in rules["closedDates"]:
            result.append(str(day))
        day += timedelta(days=1)
    return result


def s3():
    return boto3.client(
        "s3", config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"})
    )


def storefront(profile, rules):
    """Whitelist public fields; never expose Telegram identity, order data or private keys."""
    pk = profile["pk"]
    client = s3()

    def media(key):
        if key and key.startswith("media/"):
            return client.generate_presigned_url(
                "get_object", Params=dict(Bucket=bucket_name(), Key=key), ExpiresIn=900
            )

    choices = dates(rules)
    used = {c["sk"][4:]: c["used"] for c in db.rows(pk, "CAP#")}
    slots = [dict(date=d, remaining=max(0, rules["dailyCapacity"] - used.get(d, 0))) for d in choices]
    products = []
    for p in db.rows(pk, "P#"):
        if not p["active"]:
            continue
        price = effective_price(p)
        item = dict(
            id=p["id"],
            name=p["name"],
            unit=p.get("unit", "each"),
            description=p.get("desc", ""),
            sizes=p.get("sizes", []),
            price=price,
            photo=media(p.get("photoKey")),
            placeholder=p.get("placeholder")
            if p.get("placeholder") in SAMPLES or p.get("placeholder") == "none"
            else "parcel.svg",
            soldOut=p.get("stock") == 0,
        )
        if p.get("stock", 6) <= 5:
            item["stockLeft"] = p["stock"]
        if price < p["price"]:
            item["originalPrice"] = p["price"]
        products.append(item)
    return dict(
        **public_maker(profile),
        name=profile["name"],
        theme=profile["theme"],
        shopEmoji=profile["shopEmoji"],
        avatar=media(profile.get("avatarKey")),
        welcomeVoice=media(profile.get("welcomeVoiceKey")),
        products=products,
        dates=slots,
        rules={k: v for k, v in rules.items() if k not in ("pk", "sk", "rev")},
    )


def clean(value, limit):
    if (
        not isinstance(value, str)
        or not 0 < len(value.strip()) <= limit
        or re.search(r"[\x00-\x08\x0b-\x1f]", value)
    ):
        raise Problem(400, "Check your contact and address details.")
    return value.strip()


def validate(body):
    """Normalize customer and merge repeated lines before making reservations."""
    details = body.get("customer")
    lines = body.get("items")
    if not isinstance(details, dict) or not isinstance(lines, list) or not 1 <= len(lines) <= 50:
        raise Problem(400, "Provide customer details and 1–50 items.")
    customer = {
        k: clean(details.get(k), limit) for k, limit in (("name", 80), ("phone", 16), ("address", 500))
    }
    if not re.fullmatch(r"(?:\+91 ?)?[6-9][0-9]{9}", customer["phone"]):
        raise Problem(400, "Enter a 10-digit Indian mobile number.")
    customer["phone"] = customer["phone"][-10:]
    quantities = Counter()
    for line in lines:
        if not isinstance(line, dict):
            raise Problem(400, "Invalid order line.")
        key = line.get("id")
        qty = line.get("qty")
        if (
            not isinstance(key, str)
            or not re.fullmatch("[a-zA-Z0-9_-]{1,64}", key)
            or type(qty) != int
            or not 1 <= qty <= 1000000
        ):
            raise Problem(400, "Invalid product or quantity.")
        quantities[key] += qty
    return quantities, customer


def book(profile, rules, body):
    """Condition every catalog snapshot on the catalog revision and reserve all resources together."""
    pk = profile["pk"]
    quantities, customer = validate(body)
    day = body.get("deliveryDate")
    key = body.get("requestId", uuid4().hex)
    if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{32}", key):
        raise Problem(400, "Invalid request ID.")
    order_id = hashlib.sha256(f"{pk}:{key}".encode()).hexdigest()[:32]
    order_key = "O#" + order_id
    existing = db.get(pk, order_key)
    if existing:
        return receipt(profile, existing)
    if day not in dates(rules):
        raise Problem(400, "Choose an available delivery date.")
    quantity = sum(quantities.values())
    cap = rules["dailyCapacity"]
    if quantity > cap:
        raise Problem(409, f"Maximum {cap} units per delivery day.")
    cap_key = f"CAP#{day}"
    ops = [
        db.op(
            "ConditionCheck",
            dict(pk=pk, sk="PROFILE"),
            "attribute_not_exists(resetting) AND attribute_exists(pk)",
        ),
        db.op("ConditionCheck", dict(pk=pk, sk="RULES"), "rev=:v", {":v": rules["rev"]}),
        db.op(
            "Update",
            dict(pk=pk, sk=cap_key),
            "attribute_not_exists(#u) OR #u <= :limit",
            {":limit": cap - quantity, ":cap": cap, ":zero": 0, ":qty": quantity},
            "SET cap=:cap, #u=if_not_exists(#u,:zero)+:qty",
            {"#u": "used"},
        ),
    ]
    items = []
    for product_id, qty in quantities.items():
        sk = "P#" + product_id
        p = db.get(pk, sk)
        if not p or not p["active"]:
            raise Problem(409, "A product is no longer available.")
        items.append(
            dict(id=product_id, qty=qty, name=p["name"], price=effective_price(p), limited="stock" in p)
        )
        if "stock" in p:
            ops.append(
                db.op(
                    "Update",
                    dict(pk=pk, sk=sk),
                    "#s>=:q AND active=:yes",
                    {":q": qty, ":yes": True, ":one": 1},
                    "SET #s=#s-:q ADD rev :one",
                    {"#s": "stock"},
                )
            )
        else:
            ops.append(
                db.op(
                    "ConditionCheck",
                    dict(pk=pk, sk=sk),
                    "attribute_not_exists(#s) AND active=:yes",
                    {":yes": True},
                    names={"#s": "stock"},
                )
            )
    total = sum(line["qty"] * line["price"] for line in items)
    expected = (total * rules["advancePercent"] + 99) // 100
    if body.get("quotedTotal", total) != total or body.get("quotedPay", expected) != expected:
        raise Problem(409, "Prices changed. Refresh and review your order.")
    now = datetime.now(timezone.utc).isoformat()
    order = dict(
        pk=pk,
        sk=order_key,
        orderId=order_id,
        deliveryDate=day,
        items=items,
        customer=customer,
        total=total,
        expectedPay=expected,
        paymentStatus="PENDING",
        amountReceived=0,
        upiVpa=profile["upiVpa"],
        payeeName=profile.get("payeeName") or profile["name"],
        createdAt=now,
        status="AWAITING_PROOF",
        statusHistory=[dict(status="AWAITING_PROOF", at=now)],
    )
    ops.append(db.op("Put", order, "attribute_not_exists(pk)"))
    for attempt in range(8):
        try:
            db.transact(ops)
            return receipt(profile, order)
        except ClientError as e:
            if e.response["Error"]["Code"] != "TransactionCanceledException":
                raise
            reasons = {r["Code"] for r in e.response.get("CancellationReasons", [])}
            if "TransactionConflict" in reasons and attempt < 7:
                time.sleep(random.uniform(0.01, 0.04) * (attempt + 1))
                continue
            existing = db.get(pk, order_key)
            if existing:
                return receipt(profile, existing)
            remaining = max(0, cap - (db.get(pk, cap_key) or {}).get("used", 0))
            if remaining < quantity:
                raise Problem(409, f"{day}: {remaining} units left.")
            for line in items:
                p = db.get(pk, "P#" + line["id"])
                if not p or not p["active"] or p.get("stock", line["qty"]) < line["qty"]:
                    left = p.get("stock", 0) if p and p["active"] else 0
                    raise Problem(409, f"{line['name']}: {left} left.")
            raise Problem(409, "Catalog changed. Refresh and try again.")


def receipt(profile, order):
    """A retry starts the same named execution, without a second stock decrement."""
    if order["status"] != "AWAITING_PROOF":
        raise Problem(409, "Order already submitted. Check your order status.")
    order_id = order["orderId"]
    try:
        boto3.client("stepfunctions").start_execution(
            stateMachineArn=os.environ["STATE_MACHINE_ARN"],
            name=order_id,
            input=json.dumps(dict(slug=profile["slug"], orderId=order_id)),
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ExecutionAlreadyExists":
            raise
    return payment_data(profile, order)


def payment_data(profile, order):
    vpa = order.get("upiVpa", profile["upiVpa"])
    note = "Ribbon Order " + ref(order)
    payee = order.get("payeeName") or profile.get("payeeName") or profile["name"]
    link = urlencode(dict(pa=vpa, pn=payee, am=order["expectedPay"], cu="INR", tn=note, tr=ref(order)))
    return dict(
        orderId=order["orderId"],
        displayOrderId=ref(order),
        note=note,
        payeeName=payee,
        deliveryDate=order["deliveryDate"],
        total=order["total"],
        expectedPay=order["expectedPay"],
        upiLink="upi://pay?" + link,
        upiVpa=vpa,
    )


def proof(order, slug, action, body):
    """Only issue short-lived, order-scoped uploads; never mark a screenshot as paid."""
    if order["status"] != "AWAITING_PROOF":
        raise Problem(409, "Order is no longer waiting for a screenshot.")
    mime = body.get("type")
    if mime not in ("image/jpeg", "image/png"):
        raise Problem(400, "Upload a JPG or PNG.")
    ext = "png" if mime == "image/png" else "jpg"
    key = f"proofs/{slug}/{order['orderId']}.{ext}"
    client = s3()
    limit = 5 * 1024 * 1024
    if action == "proof-url":
        return client.generate_presigned_post(
            bucket_name(),
            key,
            Fields={"Content-Type": mime},
            Conditions=[{"Content-Type": mime}, ["content-length-range", 1, limit]],
            ExpiresIn=300,
        )
    obj = client.get_object(Bucket=bucket_name(), Key=key)
    sig = b"\x89PNG\r\n\x1a\n" if ext == "png" else b"\xff\xd8\xff"
    if (
        obj["ContentLength"] > limit
        or obj["ContentType"] != mime
        or not obj["Body"].read(8).startswith(sig)
    ):
        raise Problem(400, "Invalid screenshot.")
    if not order.get("taskToken"):
        raise Problem(409, "Reservation starting. Retry in a few seconds.")
    try:
        boto3.client("stepfunctions").send_task_success(
            taskToken=order["taskToken"], output=json.dumps({"key": key, "etag": obj["ETag"]})
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] in ("TaskTimedOut", "InvalidToken", "TaskDoesNotExist"):
            raise Problem(409, "Already submitted or expired. Check order status.")
        raise
    return {"status": "ANALYZING"}


def status(order):
    link = tracking(order["tracking"]["value"]) if order.get("tracking") else None
    return dict(
        status=order["status"],
        progress=order.get("statusHistory", []),
        tracking=link,
        displayOrderId=ref(order),
        total=order["total"],
        expectedPay=order["expectedPay"],
        amountReceived=received(order),
        deliveryDate=order["deliveryDate"],
        items=[{k: i[k] for k in ("name", "qty", "price")} for i in order["items"]],
    )


def route(event):
    method = event["requestContext"]["http"]["method"]
    path = event["rawPath"].removeprefix("/live/")
    path = path.lstrip("/")
    if method == "GET" and path == "health":
        return 200, {"status": "ok"}
    match = re.fullmatch(
        r"store/([a-z0-9-]{1,64})(/orders(?:/([a-f0-9]{32})(?:/(proof-url|proof))?)?)?", path
    )
    if not match:
        raise Problem(404, "Not found.")
    slug, orders, oid, action = match.groups()
    pk = "M#" + slug
    body = {}
    if method == "POST":
        raw = event.get("body") or "{}"
        if len(raw) > 16384:
            raise Problem(413, "Request too large.")
        body = json.loads(base64.b64decode(raw) if event.get("isBase64Encoded") else raw)
        if not isinstance(body, dict):
            raise Problem(400, "Invalid request.")
    if oid:
        profile = db.get(pk, "PROFILE")
        if not profile or profile.get("resetting"):
            raise Problem(404, "Order not found.")
        order = db.get(pk, "O#" + oid)
        if not order:
            raise Problem(404, "Order not found.")
        if method == "GET" and not action:
            result = status(order)
            if order["status"] == "AWAITING_PROOF":
                result["payment"] = payment_data(profile, order)
            return 200, result
        if method == "POST" and action:
            return 200, proof(order, slug, action, body)
    else:
        profile = db.get(pk, "PROFILE")
        if not profile or not profile.get("live") or profile.get("resetting"):
            raise Problem(404, "This shop hasn’t published its catalog yet.")
        rules = {**DEFAULTS, **db.get(pk, "RULES")}
        if method == "GET" and not orders:
            return 200, storefront(profile, rules)
        if method == "POST" and orders:
            return 201, book(profile, rules, body)
    raise Problem(405, "Method not allowed.")


def lambda_handler(event, context):
    """Return JSON without logging private payloads."""
    try:
        code, data = route(event)
    except Problem as e:
        code, data = e.status, {"error": str(e)}
    except (ValueError, UnicodeError):
        code, data = 400, {"error": "Invalid input."}
    except ClientError as e:
        reason = e.response["Error"]["Code"]
        logging.error("AWS operation %s: %s", e.operation_name, reason)
        code = 409 if reason in ("NoSuchKey", "ConditionalCheckFailedException") else 503
        data = {"error": "Couldn’t complete your request. Please retry."}
    return dict(
        statusCode=code,
        body=json.dumps(data),
        headers={"content-type": "application/json", "cache-control": "no-store"},
    )
