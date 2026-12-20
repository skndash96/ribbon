"""Consistent reads and low-level transaction helpers."""

import os
from decimal import Decimal
import boto3
from boto3.dynamodb.types import TypeSerializer
from boto3.dynamodb.conditions import Key
from common.aws import table


def plain(value):
    """Normalize DynamoDB integer values for JSON and model validation."""
    if isinstance(value, Decimal):
        return int(value)
    if isinstance(value, list):
        return [plain(v) for v in value]
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    return value


def get(pk, sk):
    """Fetch one item without index lag."""
    return plain(table().get_item(Key=dict(pk=pk, sk=sk), ConsistentRead=True).get("Item"))


def rows(pk, prefix=""):
    """Read a partition prefix, including all pages."""
    t = table()
    condition = Key("pk").eq(pk)
    if prefix:
        condition &= Key("sk").begins_with(prefix)
    args = dict(KeyConditionExpression=condition, ConsistentRead=True)
    while True:
        page = t.query(**args)
        yield from plain(page["Items"])
        if not page.get("LastEvaluatedKey"):
            return
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def op(kind, item, condition="", values=None, update="", names=None):
    """Build a transaction operation using serialized values, never interpolated input."""
    serializer = TypeSerializer()

    def encode(data):
        return {k: serializer.serialize(v) for k, v in data.items()}

    args = {"TableName": os.environ["TABLE"], "Item" if kind == "Put" else "Key": encode(item)}
    if values:
        args["ExpressionAttributeValues"] = encode(values)
    if names:
        args["ExpressionAttributeNames"] = names
    if condition:
        args["ConditionExpression"] = condition
    if update:
        args["UpdateExpression"] = update
    return {kind: args}


def transact(ops):
    """Apply the entire list or none of it."""
    boto3.client("dynamodb").transact_write_items(TransactItems=ops)
