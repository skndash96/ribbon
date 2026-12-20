"""Exercise private reset challenges and isolated cleanup with in-memory AWS."""

from unittest.mock import Mock
import boto3
import pytest
from common import db, tg
from common.aws import table
from tg_webhook import app, erase, reset


def say(text, chat=101):
    app._message({"chat": {"id": chat, "type": "private"}, "from": {"id": chat}, "text": text})


def click(nonce, choice="next", sender=101):
    app._callback(
        {
            "from": {"id": sender},
            "id": "press",
            "message": {"chat": {"id": 101, "type": "private"}},
            "data": f"reset:{nonce}:{choice}",
        }
    )


@pytest.fixture
def account(shop, monkeypatch):
    shop.update(chatId="101", live=True)
    t = table()
    for row in [
        shop,
        dict(pk="CHAT#101", sk="OWNER", slug="shop"),
        dict(pk="CHAT#101", sk="DRAFT"),
        dict(pk="CHAT#101", sk="PROMO#temp"),
        dict(pk="M#shop", sk="PROMO#saved"),
        dict(pk="M#shop", sk="P#cake"),
        dict(pk="M#shop-other", sk="PROFILE", chatId="102"),
    ]:
        t.put_item(Item=row)
    monkeypatch.setenv("BUCKET", "mock-ribbon-media")
    monkeypatch.setenv("STATE_MACHINE_ARN", "arn:aws:states:ap-south-1:000000000000:stateMachine:Orders")
    s3 = boto3.client("s3")
    s3.create_bucket(
        Bucket="mock-ribbon-media", CreateBucketConfiguration={"LocationConstraint": "ap-south-1"}
    )
    flow = Mock()
    original = boto3.client
    monkeypatch.setattr(
        boto3,
        "client",
        lambda service, **kw: flow if service == "stepfunctions" else original(service, **kw),
    )
    monkeypatch.setattr(reset, "enqueue", Mock())
    monkeypatch.setattr(tg, "answer_callback", Mock())
    return s3, flow


def authorize():
    say("/reset")
    nonce = db.get("CHAT#101", "RESET")["nonce"]
    click(nonce)
    say("RESET")
    reset.enqueue.assert_called_once()
    return dict(chat="101", nonce=nonce)


def test_restart_is_not_account_deletion(account):
    reset.restart(101)
    assert not db.get("CHAT#101", "DRAFT") and not db.get("CHAT#101", "PROMO#temp")
    assert db.get("CHAT#101", "OWNER") and db.get("M#shop", "PROMO#saved")
    assert db.get("M#shop", "P#cake")


def test_challenge_rejects_stale_foreign_and_unconfirmed_input(account):
    say("/reset")
    stale = db.get("CHAT#101", "RESET")["nonce"]
    say("/reset")
    nonce = db.get("CHAT#101", "RESET")["nonce"]
    click(stale)
    click(nonce, sender=102)
    say("RESET")
    assert db.get("CHAT#101", "RESET")["stage"] == "ask"
    click(nonce)
    say("reset")
    say("/cancel")
    say("RESET")
    reset.enqueue.assert_not_called()
    assert db.get("M#shop", "PROFILE") and db.get("CHAT#101", "DRAFT")


def test_erase_and_replay_are_scoped(account):
    s3, flow = account
    oid = "a" * 32
    job = "ribbon-catalog-" + "e" * 32
    for row in [
        dict(pk="M#shop", sk="O#" + oid, orderId=oid, status="PAID", precheck={"utr": "other"}),
        dict(pk="UTR#other", sk="USED", orderId="b" * 32),
        dict(pk="JOB#" + job, sk="META", chatId="101", maker="M#shop"),
        dict(pk="JOB#other", sk="META", chatId="102"),
    ]:
        table().put_item(Item=row)
    for key in [
        "media/photos/shop/a",
        "media/photos/shop-other/b",
        "marketing/shop/card",
        "proofs/shop/proof",
        "media/voice/pending-101/a",
        "transcripts/" + job + ".json",
    ]:
        s3.put_object(Bucket="mock-ribbon-media", Key=key, Body=b"sample")
    flow.describe_execution.return_value = dict(
        status="RUNNING", input='{"slug":"shop","orderId":"' + oid + '"}'
    )
    event = authorize()
    erase.lambda_handler(event, None)
    assert not list(db.rows("M#shop")) and not list(db.rows("CHAT#101"))
    assert db.get("M#shop-other", "PROFILE") and db.get("UTR#other", "USED")
    assert db.get("JOB#other", "META") and not db.get("JOB#" + job, "META")
    assert [o["Key"] for o in s3.list_objects_v2(Bucket="mock-ribbon-media")["Contents"]] == [
        "media/photos/shop-other/b"
    ]
    flow.stop_execution.assert_called_once()
    table().put_item(Item=dict(pk="CHAT#101", sk="SETUP"))
    erase.lambda_handler(event, None)
    assert db.get("CHAT#101", "SETUP")


def test_failure_retains_ownership_and_retry_resumes(account, monkeypatch):
    event = authorize()
    with monkeypatch.context() as patch:
        patch.setattr(erase, "purge_prefix", Mock(side_effect=RuntimeError()))
        erase.lambda_handler(event, None)
    assert db.get("CHAT#101", "RESET")["stage"] == "failed"
    assert db.get("CHAT#101", "OWNER") and not db.get("M#shop", "PROFILE")["live"]
    erase.lambda_handler(event, None)
    assert not db.get("CHAT#101", "OWNER")
