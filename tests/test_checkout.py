"""Order rules, transaction cancellation, redaction and inventory release."""

from unittest.mock import Mock
import pytest
from common import db
from order_flow.finalize import transition
from store_api import app
from test_catalog import publish


@pytest.fixture
def checkout(shop, monkeypatch):
    p = publish(shop)[0]
    rules = db.get(shop["pk"], "RULES")
    args = dict(
        items=[dict(id=p["id"], qty=1, price=1), dict(id=p["id"], qty=2)],
        customer=dict(name="Customer", phone="+91 9876543210", address="Test"),
        deliveryDate=app.dates(rules)[0],
        requestId="a" * 32,
    )
    monkeypatch.setenv("STATE_MACHINE_ARN", "test")
    original = app.boto3.client
    monkeypatch.setattr(
        app.boto3,
        "client",
        lambda name, **kw: Mock() if name == "stepfunctions" else original(name, **kw),
    )
    return shop, rules, args, p


def test_retry_tamper_conflict_release(checkout):
    profile, rules, args, product = checkout
    result = app.book(profile, rules, args)
    assert result["expectedPay"] == 600
    assert app.book(profile, rules, args) == result
    order = db.get(profile["pk"], "O#" + result["orderId"])
    assert len(order["items"]) == 1 and "customer" not in app.status(order)
    with pytest.raises(app.Problem, match="1 left"):
        app.book(profile, rules, dict(args, requestId="b" * 32))
    assert db.get(profile["pk"], "CAP#" + args["deliveryDate"])["used"] == 3
    assert transition(order, "AWAITING_PROOF", "EXPIRED")
    assert not transition(db.get(profile["pk"], order["sk"]), "AWAITING_PROOF", "EXPIRED")
    assert db.get(profile["pk"], product["sk"])["stock"] == 4
    assert db.get(profile["pk"], "CAP#" + args["deliveryDate"])["used"] == 0


def test_lead_closure_cutoff_and_capacity(checkout):
    profile, rules, args, _ = checkout
    for changes in (
        dict(leadDays=2),
        dict(closedDates=[args["deliveryDate"]]),
        dict(cutoffDate=args["deliveryDate"]),
        dict(dailyCapacity=2),
    ):
        with pytest.raises(app.Problem):
            app.book(profile, dict(rules, **changes), args)
    assert not list(db.rows(profile["pk"], "O#"))


def test_reject_malformed_quantity_and_phone(checkout):
    _, _, args, _ = checkout
    for value in (0, -1, True, 1.5, "1"):
        with pytest.raises(app.Problem):
            app.validate(dict(args, items=[dict(id="a", qty=value)]))
    with pytest.raises(app.Problem):
        app.validate(dict(args, customer=dict(args["customer"], phone="1234567890")))
