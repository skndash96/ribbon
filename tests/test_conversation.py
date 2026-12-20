"""Exercise chat turns with isolated DynamoDB, including real seller phrasing."""

from unittest.mock import Mock

from common import conversation, db, desk, tg, guide
from common.aws import table
from store_api import app
from tg_webhook import orders
from test_catalog import click
from test_phase5 import make_order


def test_read_and_suggest_photo_are_not_new_products(shop, monkeypatch):
    monkeypatch.setenv("BUCKET", "test")
    desk.prepare(1, shop, dict(items=[dict(name="chocolate cake", price=500)]), [])
    click(shop, "apply")
    shop = db.get(shop["pk"], "PROFILE")
    original = desk.products(shop)[0]
    monkeypatch.setattr(desk, "interpret_message", Mock(side_effect=AssertionError("Not an edit")))
    desk.handle(1, shop, "can you add images of your choice to my website catalog items")
    d = desk.recent(1, "DRAFT")
    assert not d["new"] and d["changes"][original["id"]]["after"]["placeholder"] == "ribbon0.webp"
    assert desk.products(shop) == [original]
    assert any(
        "ribbon0.webp" in b.get("url", "") for row in tg.send_message.call_args.args[2] for b in row
    )
    tg.send_message.reset_mock()
    desk.handle(1, shop, "what items are there in my catalog")
    reply = " ".join(call.args[1] for call in tg.send_message.call_args_list)
    assert "chocolate cake" in reply and "₹500" in reply
    assert desk.recent(1, "DRAFT") == d
    click(shop, "apply")
    assert len(desk.products(shop)) == 1
    product = app.storefront(shop, db.get(shop["pk"], "RULES"))["products"][0]
    assert product["placeholder"] == "ribbon0.webp"
    desk.handle(1, shop, "can you add images of your choice to my website catalog items")
    click(shop, "cancel")
    assert desk.recent(1, "DRAFT") is None


def test_guided_catalog_interruption_and_declining_optional_fields(shop, monkeypatch):
    monkeypatch.setattr(conversation, "plan", Mock(return_value=dict(intent="change")))
    monkeypatch.setattr(
        desk, "interpret_message", Mock(return_value=dict(items=[dict(name="Brownies")]))
    )
    desk.handle(1, shop, "Brownies")
    assert desk.recent(1, "DRAFT")["mode"] == "price"
    desk.handle(1, shop, "skip")
    assert not desk.products(shop)
    desk.handle(1, shop, "350")
    assert desk.recent(1, "DRAFT")["questions"][0][1] == "unit"
    desk.handle(1, shop, "500 g")
    desk.handle(1, shop, "what items are there in my catalog")
    assert desk.recent(1, "DRAFT")["questions"][0][1] == "photo"
    desk.handle(1, shop, "no image")
    assert desk.recent(1, "DRAFT")["mode"] == "review"
    click(shop, "details")
    desk.handle(1, shop, "7")
    desk.handle(1, shop, "use defaults")
    assert not desk.products(shop)
    click(shop, "apply")
    p = desk.products(shop)[0]
    assert (p["price"], p["stock"], p["unit"], p["placeholder"]) == (350, 7, "500 g", "none")


def test_multi_field_reply_keeps_original_and_prevents_guesses(shop, monkeypatch):
    desk.prepare(1, shop, dict(items=[dict(name="Pie", price=350)]), [], guided=True)
    answer = dict(intent="draft", fields=[dict(key="unit", value="box"), dict(key="stock", value="8")])
    monkeypatch.setattr(conversation, "plan", lambda *a: answer)
    desk.handle(1, shop, "per box, 8 in stock")
    d = desk.recent(1, "DRAFT")
    assert d["questions"][0][1] == "photo"
    answer["fields"] = [dict(key="price", value="999")]
    desk.handle(1, shop, "what is a placeholder?")
    assert desk.recent(1, "DRAFT") == d
    desk.handle(1, shop, "sample image")
    click(shop, "apply")
    p = desk.products(shop)[0]
    assert (p["price"], p["unit"], p["stock"]) == (350, "box", 8)


def test_csv_and_order_choices_do_not_grant_payment_authority(shop, monkeypatch):
    order = make_order(shop)
    orders.listing(1, shop, "all", 0)
    option = desk.recent(1, "OPTIONS")
    assert guide.selection(option, "RB-AAAAAAAA").endswith(":open")
    assert not guide.selection(option, "money received")
    assert not desk.recent(2, "OPTIONS")
    orders.dashboard(1, shop, "dash:csv")
    send = Mock()
    monkeypatch.setattr(tg, "send_csv", send)
    desk.handle(1, shop, "7 days")
    send.assert_called_once()
    assert db.get(shop["pk"], order["sk"])["status"] == "AWAITING_PROOF"


def test_dispatch_tracking_needs_preview_and_confirm(shop, monkeypatch):
    o = make_order(shop)
    o["status"] = "PAID"
    table().put_item(Item=o)
    monkeypatch.setattr(orders.cards, "get_param_or_default", lambda *a: "https://test.example")
    orders.callback(1, shop, "ord:" + o["orderId"] + ":dispatch")
    orders.review_tracking(1, desk.recent(1, "PENDING"), "https://example.org/ride")
    assert not db.get(o["pk"], o["sk"]).get("tracking")
    orders.confirm_tracking(1, shop, desk.recent(1, "PENDING")["token"])
    current = db.get(o["pk"], o["sk"])
    assert current["status"] == "OUT_FOR_DELIVERY" and current["tracking"]["type"] == "link"
