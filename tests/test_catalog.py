"""Exercise catalog review against an in-memory DynamoDB."""

from unittest.mock import Mock
import boto3
import pytest
from common import db, desk, extraction
from common.catalog import changed, effective_price


def test_unsupported_model_defaults_do_not_become_prices():
    output=extraction.grounded("save_catalog",dict(theme="festive-berry",shopEmoji="🎂",detectedLanguage="en",
        items=[dict(name="Cake",stock=10,price=500)],rules=dict(cutoffDate="2026-12-20",dailyCapacity=10)),
        "I sell cake")
    assert output["items"]==[dict(name="Cake")]
    assert not output["rules"]


def test_quick_buttons_preview_then_apply(shop):
    rows=publish(shop)
    desk.stock(1,shop)
    command=desk.tg.send_message.call_args.args[2][0][0]["callback_data"]
    assert len(command.encode())<=64
    desk.callback(1,shop,command)
    assert desk.products(shop)==rows
    click(shop,"apply")
    assert sorted(p["stock"] for p in desk.products(shop))==[4,5]
    desk.callback(1,shop,command)
    assert not desk.recent(1,"DRAFT")


def click(p, cmd):
    d = desk.recent(1, "DRAFT")
    desk.callback(1, p, "c:" + d["token"] + ":" + cmd)


def publish(shop):
    desk.prepare(
        1,
        shop,
        dict(items=[dict(name=name, price=200, stock=4) for name in ["Chocolate Cake", "Vanilla Cake"]]),
        [],
    )
    assert not desk.products(shop)
    click(shop, "apply")
    assert db.get(shop["pk"], "PROFILE")["live"]
    return desk.products(shop)


def test_missing_price_and_photo(shop):
    desk.prepare(1, shop, dict(items=[dict(name="Cupcake")]), [], "key")
    assert desk.recent(1, "DRAFT")["mode"] == "price"
    desk.handle(1, shop, "250")
    click(shop, "edit")
    click(shop, "0")
    desk.handle(1, shop, "300")
    click(shop, "apply")
    p = desk.products(shop)[0]
    assert (p["price"], p["photoKey"]) == (300, "key")


@pytest.mark.parametrize("term", ["cake", "unknown"])
def test_resolve_ambiguous_or_missing_then_delete(shop, term):
    rows = publish(shop)
    desk.prepare(1, shop, dict(actions=[dict(action="delete", target=term)]), rows)
    assert desk.recent(1, "DRAFT")["mode"] == "pick"
    click(shop, "0")
    click(shop, "apply")
    assert len(desk.products(shop)) == 2
    click(shop, "yes")
    assert len(desk.products(shop)) == 1


def test_bulk_mixed_idempotent_and_stale(shop):
    rows = publish(shop)
    actions = [dict(action="disable", target=p["name"]) for p in rows]
    actions.extend(
        [
            dict(action="add_stock", target="Chocolate", delta=2),
            dict(action="rename", target="Chocolate", newName="Dark Cake"),
        ]
    )
    desk.prepare(1, shop, dict(items=[dict(name="Tea", price=10)], actions=actions), rows)
    click(shop, "apply")
    assert all(p["active"] for p in desk.products(shop))
    cmd = "c:" + desk.recent(1, "DRAFT")["token"] + ":yes"
    desk.callback(1, shop, cmd)
    desk.callback(1, shop, cmd)
    fresh = desk.products(shop)
    assert len(fresh) == 3
    assert next(p for p in fresh if p["name"] == "Dark Cake")["stock"] == 6
    desk.prepare(1, shop, dict(actions=[dict(action="set_stock", target="Chocolate", stock=12)]), rows)
    click(shop, "apply")
    assert desk.products(shop) == fresh


@pytest.mark.parametrize(
    "text",
    ["चॉकलेट केक का स्टॉक 5 करो", "chocolate cake ka stock 5 kar do", "set chocolate cake stock to 5"],
)
def test_extraction_to_card(shop, monkeypatch, text):
    publish(shop)
    client = Mock()
    tool = dict(
        name="manage_catalog", input=dict(actions=[dict(action="set_stock", target="चॉकलेट केक", stock=5)])
    )
    client.converse.return_value = dict(output=dict(message=dict(content=[dict(toolUse=tool)])))
    monkeypatch.setattr(extraction, "get_param", lambda _: "stub")
    original = boto3.client
    monkeypatch.setattr(
        boto3, "client", lambda name, **kw: client if name == "bedrock-runtime" else original(name, **kw)
    )
    desk.handle(1, shop, text)
    assert "stock 5" in desk.tg.send_message.call_args.args[1]
    click(shop, "apply")
    assert sorted(p["stock"] for p in desk.products(shop)) == [4, 5]


def test_discount_dates():
    from datetime import date

    p = changed({"price": 501}, dict(action="set_discount", discountPct=20, discountUntil="2026-12-25"))
    assert effective_price(p, date(2026, 12, 25)) == 401
    assert effective_price(p, date(2026, 12, 26)) == 501
