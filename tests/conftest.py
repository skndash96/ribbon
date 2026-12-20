"""Local source imports for Lambda unit tests."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from unittest.mock import Mock
import boto3
import pytest
from moto import mock_aws
from common import desk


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
