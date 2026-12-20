"""End-to-end workflow transitions against DynamoDB, with external services stubbed."""

import csv
import io
from datetime import datetime, timedelta
from unittest.mock import Mock

from common import db, tg
from common.aws import table
from common.orders import IST, public_maker, tracking, received
from order_flow import workflow, cards
from order_flow.analyze_payment import evaluate
from order_flow.finalize import transition
from tg_webhook import orders, settings
from store_api.app import status


def make_order(shop):
    oid = "a" * 32
    row = dict(
        pk=shop["pk"],
        sk="O#" + oid,
        orderId=oid,
        status="AWAITING_PROOF",
        items=[dict(id="cake", name="Cake", price=200, qty=1, limited=True)],
        total=200,
        expectedPay=100,
        customer=dict(name="=Bad <text>", phone="9876543210", address="Lane & house"),
        createdAt=datetime.now(IST).isoformat(),
        deliveryDate=str(datetime.now(IST).date()),
        statusHistory=[],
    )
    table().put_item(Item=row)
    return row


def test_duplicate_reference_and_disagreement(shop):
    at = datetime.now(IST)
    order = make_order(shop)
    fields = dict(
        amount="100.00",
        currency="INR",
        status="success",
        timestamp=at.isoformat(),
        utr="123456789102",
        payeeName="Other",
        payeeVpa="SHOP@UPI",
    )

    def color(o=order, text="₹100", **updates):
        return evaluate(o, shop, dict(fields, **updates), text, at)["color"]

    assert color() == "GREEN" and color() == "GREEN"
    assert color(dict(order, orderId="second")) == "RED"
    assert color(amount="120") == "RED"
    assert color(text="₹1100") == "RED"
    assert color(timestamp=(at - timedelta(hours=4)).isoformat()) == "RED"
    assert color(timestamp=(at + timedelta(minutes=1)).isoformat()) == "RED"
    assert color(payeeVpa="wrong@upi", payeeName="Shop") == "RED"
    assert color(status="pending") == "RED"
    assert color(text="") == "AMBER"
    assert color(utr="") == "AMBER"


def test_review_dispatch_dashboard_csv(shop, monkeypatch):
    o = make_order(shop)
    get = lambda: db.get(o["pk"], o["sk"])

    def task(action, **kw):
        workflow.lambda_handler(dict(orderId=o["orderId"], slug=shop["slug"], action=action, **kw), None)

    task("proof", token="proof-key")
    transition(get(), "AWAITING_PROOF", "ANALYZING")
    task("review", token="secret-token")
    assert get()["reviewToken"] == "secret-token" and "taskToken" not in get()
    monkeypatch.setattr(cards, "get_param_or_default", lambda *a: "https://test.example")
    text, keyboard = cards.card(shop, get())
    assert "&lt;text&gt;" in text and "secret-token" not in str(keyboard)
    assert all(len(b.get("callback_data", "").encode()) <= 64 for row in keyboard for b in row)
    assert "wa.me/919876543210" in cards.customer_link(shop, o)
    task("paid")
    task("dispatch", token="dispatch-key")

    def tap(action):
        orders.callback("1", shop, "ord:" + o["orderId"] + ":" + action)

    tap("prep")
    assert get()["dispatchToken"] == "dispatch-key"
    assert received(get()) == 100
    task("sent", status="OUT_FOR_DELIVERY")
    tap("track")
    orders.add_tracking(1, shop, db.get("CHAT#1", "PENDING"), " javascript:alert(1)\x00")
    public = status(get())
    assert public["tracking"]["type"] == "text"
    assert (
        not {"customer", "proofKey", "precheck", "taskToken", "reviewToken", "dispatchToken"}
        & public.keys()
    )
    tap("finish")
    orders.summary(1, shop)
    assert "Outstanding balances ₹100" in tg.send_message.call_args.args[1]
    tap("balance")
    tap("balance")
    assert get()["status"] == "COMPLETED" and received(get()) == 200
    send = Mock()
    monkeypatch.setattr(tg, "send_csv", send)
    orders.export(1, shop, 1)
    rows = list(csv.reader(io.StringIO(send.call_args.args[1].decode("utf-8-sig"))))
    assert rows[1][2].startswith("'=")
    assert rows[1][5:8] == ["200", "0", "PAID"]


def test_opt_in_contacts_and_settings(shop):
    settings.screen(1, "contact")
    state = lambda: db.get("CHAT#1", "SETUP")
    profile = lambda: db.get(shop["pk"], "PROFILE")
    settings.callback(1, shop, state(), "cfg:contact:calls")
    settings.input_message(1, shop, state(), dict(text="+91 9876543210"), None, None)
    assert public_maker(profile()) == dict(callNumber="919876543210")
    settings.screen(1, "contact")
    settings.callback(1, shop, state(), "cfg:contact:private")
    assert public_maker(profile()) == {}
    settings.screen(1, "avatar")
    settings.callback(1, shop, state(), "cfg:avatar:gardener")
    assert public_maker(profile())["avatarId"] == "gardener"
    assert tracking("https://example.com")["type"] == "link"
    assert tracking("https://invalid port")["type"] == "text"


def test_expiration_restores_hold_only_once(shop):
    o = make_order(shop)
    for sk, values in [("P#cake", {"stock": 0, "rev": 1}), ("CAP#" + o["deliveryDate"], {"used": 1})]:
        table().put_item(Item=dict(pk=shop["pk"], sk=sk, **values))
    transition(o, "AWAITING_PROOF", "ANALYZING")
    for action in ["review", "remind", "remind"]:
        workflow.lambda_handler(
            dict(orderId=o["orderId"], slug="shop", action=action, token="abc"), None
        )
    assert db.get(shop["pk"], "P#cake")["stock"] == 1
    assert db.get(shop["pk"], "CAP#" + o["deliveryDate"])["used"] == 0
