"""Live, isolated checkout/analysis/dispatch test. No Telegram recipients or real transfers."""

import argparse
import io
import os
import secrets
import sys
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import boto3
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
os.environ.setdefault("AWS_DEFAULT_REGION", "ap-south-1")
from common import db
from common.aws import table
from common.orders import IST
from tg_webhook import orders


def fixture(utr, amount):
    """Plain test document, deliberately not a mockup of a banking app."""
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (1100, 950), "white")
    draw = ImageDraw.Draw(img)
    lines = [
        "SYNTHETIC TEST DATA",
        "No funds transferred",
        "Payment status: SUCCESS",
        f"Amount: INR {amount}.00",
        "Payee: Ribbon Test",
        "Payee VPA: test@upi",
        "UPI reference / UTR: " + utr,
        "Time: " + (datetime.now(IST) - timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S") + " IST",
    ]
    for i, line in enumerate(lines):
        draw.text((45, 40 + 108 * i), line, font=ImageFont.truetype("DejaVuSans.ttf", 42), fill="black")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def run(args):
    stack = boto3.client("cloudformation").describe_stacks(StackName="ribbon")["Stacks"][0]
    outputs = {v["OutputKey"]: v["OutputValue"] for v in stack["Outputs"]}
    os.environ["TABLE"] = outputs["TableName"]
    slug = "check-" + uuid.uuid4().hex[:12]
    pk = "M#" + slug
    url = outputs["ApiUrl"] + "/store/" + slug
    if args.synthetic:
        utr = "98" + "".join(secrets.choice("0123456789") for _ in range(10))
        good, bad = fixture(utr, 10), fixture(utr, 12)
    else:
        if not os.getenv("TEST_VPA"):
            raise SystemExit("Set TEST_VPA and TEST_AMOUNT for a fresh private fixture.")
        good, bad = (Path("tests/fixtures", f"{name}.png").read_bytes() for name in ("real", "tampered"))
    amount = 10 if args.synthetic else int(os.environ["TEST_AMOUNT"])
    profile = dict(
        pk=pk,
        sk="PROFILE",
        name="Ribbon Test",
        slug=slug,
        theme="craft-pastel",
        live=True,
        shopEmoji="🧶",
        upiVpa="test@upi" if args.synthetic else os.environ["TEST_VPA"],
    )
    for row in [
        profile,
        dict(sk="RULES", dailyCapacity=5, advancePercent=50, rev=1),
        dict(sk="P#item", id="item", name="Sample", price=amount * 2, stock=5, rev=1, active=True),
    ]:
        table().put_item(
            Item=dict(row, pk=pk, ttl=int(time.time()) + 172800),
            ConditionExpression="attribute_not_exists(pk)",
        )
    day = requests.get(url, timeout=20).json()["dates"][0]["date"]

    def post(path, body):
        r = requests.post(url + "/orders" + path, json=body, timeout=30)
        r.raise_for_status()
        return r.json()

    def wait(oid, field, value=None):
        deadline = time.monotonic() + 100
        while time.monotonic() < deadline:
            row = db.get(pk, "O#" + oid)
            if row.get(field) and (not value or row[field] == value):
                return row
            time.sleep(1)
        raise RuntimeError(f"{slug} {oid} stalled in {row['status']} waiting for {field}")

    print("Isolated shop", slug, flush=True)
    for index, (image, color, reason) in enumerate(
        [(good, "GREEN", ""), (bad, "RED", "Amount mismatch"), (good, "RED", "Duplicate UTR")]
    ):
        receipt = post(
            "",
            dict(
                items=[dict(id="item", qty=1)],
                deliveryDate=day,
                customer=dict(name="Synthetic", address="Example", phone="9000000000"),
            ),
        )
        oid = receipt["orderId"]
        wait(oid, "taskToken")
        mime = dict(type="image/png")
        signed = post(f"/{oid}/proof-url", mime)
        response = requests.post(
            signed["url"],
            data=signed["fields"],
            files={"file": ("fixture.png", image, "image/png")},
            timeout=20,
        )
        response.raise_for_status()
        post(f"/{oid}/proof", mime)
        order = wait(oid, "reviewToken")
        report = order["precheck"]
        reasons = [c["reason"] for c in report["checks"] if c["level"] != "ok"]
        print(oid, report["color"], reasons, flush=True)
        if report["color"] != color or not any(reason in r for r in reasons + [""]):
            orders.complete(order["reviewToken"], dict(decision="not_received"))
            raise AssertionError("Unexpected pre-check result")

        def tap(cmd):
            orders.callback("test", profile, f"ord:{oid}:{cmd}")

        if index:
            tap("no")
            wait(oid, "status", "REJECTED")
        else:
            tap("ok")
            wait(oid, "dispatchToken")
            tap("prep")
            tap("ship")
            wait(oid, "status", "OUT_FOR_DELIVERY")
            for val, kind in [("javascript:alert(1)", "text"), ("https://example.org/ride", "link")]:
                from unittest.mock import patch

                with patch.object(orders.tg, "send_message"):
                    tap("track")
                    orders.add_tracking("test", profile, db.get("CHAT#test", "PENDING"), val)
                public = requests.get(url + "/orders/" + oid, timeout=15).json()
                assert public["tracking"]["type"] == kind and "customer" not in public
            tap("balance")
            tap("finish")
            assert wait(oid, "status", "COMPLETED")["amountReceived"] == amount * 2
            print(
                "PASS simulated bank tap, preparation, dispatch, safe tracking, balance, delivery",
                flush=True,
            )
    assert db.get(pk, "P#item")["stock"] == 4
    assert db.get(pk, "CAP#" + day)["used"] == 1
    print("PASS rejected reservations released")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--synthetic", action="store_true")
    run(parser.parse_args())
