"""Exercise catalog review against an in-memory DynamoDB."""

from unittest.mock import Mock
import boto3
import pytest
from moto import mock_aws
from common import db, desk, extraction
from common.catalog import changed, effective_price


@pytest.fixture
def shop(monkeypatch):
    monkeypatch.setenv("TABLE", "shops")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-south-1")
    monkeypatch.setattr(desk.tg, "send_message", Mock())
    monkeypatch.setattr(desk, "get_param_or_default", lambda *a: "https://store.example")
    with mock_aws():
        t = boto3.resource("dynamodb").create_table(
            TableName="shops",
            AttributeDefinitions=[dict(AttributeName=k, AttributeType="S") for k in ("pk", "sk")],
            KeySchema=[
                dict(AttributeName="pk", KeyType="HASH"),
                dict(AttributeName="sk", KeyType="RANGE"),
            ],
            BillingMode="PAY_PER_REQUEST",
        )
        p = dict(pk="M#shop", sk="PROFILE", name="Shop", lang="en", upiVpa="shop@upi", slug="shop")
        t.put_item(Item=p)
        yield p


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
