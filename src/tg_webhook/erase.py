"""Retryable reset worker. Resolve the shop from a confirmed chat lock, never a supplied slug."""

import json
import logging
import os
import re
import time
from uuid import uuid4

import boto3
from boto3.dynamodb.conditions import Attr
from botocore.exceptions import ClientError
from common import db, tg
from common.aws import bucket_name, table
from tg_webhook.reset import key


def acquire(chat, nonce):
    now = int(time.time())
    try:
        result = table().update_item(
            Key=key(chat),
            ReturnValues="ALL_NEW",
            UpdateExpression="SET #s=:busy, leaseUntil=:until, workerId=:id",
            ConditionExpression="nonce=:n AND (#s IN (:queued,:failed) OR (#s=:busy AND leaseUntil<:now))",
            ExpressionAttributeNames={"#s": "stage"},
            ExpressionAttributeValues={
                ":n": nonce,
                ":busy": "working",
                ":failed": "failed",
                ":queued": "queued",
                ":until": now + 330,
                ":now": now,
                ":id": uuid4().hex,
            },
        )
        return db.plain(result["Attributes"])
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise


def stop_order(client, slug, oid):
    if not re.fullmatch("[a-f0-9]{32}", oid):
        raise ValueError("Invalid order key")
    arn = os.environ["STATE_MACHINE_ARN"].replace(":stateMachine:", ":execution:") + ":" + oid
    try:
        run = client.describe_execution(executionArn=arn)
        if run["status"] != "RUNNING":
            return
        if json.loads(run["input"]) != {"slug": slug, "orderId": oid}:
            raise ValueError("Execution mismatch")
        client.stop_execution(executionArn=arn, error="ShopReset")
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ExecutionDoesNotExist":
            raise


def clear_order(row, slug, flows):
    oid = row["sk"][2:]
    if row.get("orderId") != oid:
        raise ValueError("Invalid order")
    stop_order(flows, slug, oid)
    utr = row.get("precheck", {}).get("utr")
    if utr:
        # A red duplicate report can point to another shop's claim.
        try:
            table().delete_item(
                Key=dict(pk="UTR#" + utr, sk="USED"),
                ConditionExpression="orderId=:id",
                ExpressionAttributeValues={":id": oid},
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
                raise


def purge_prefix(client, prefix):
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket_name(), Prefix=prefix):
        objects = [{"Key": o["Key"]} for o in page.get("Contents", []) if o["Key"].startswith(prefix)]
        if objects:
            result = client.delete_objects(
                Bucket=bucket_name(), Delete=dict(Objects=objects, Quiet=True)
            )
            if result.get("Errors"):
                raise RuntimeError("Incomplete media cleanup")


def clear_jobs(chat, slug, s3):
    # Early JOB records predate a chat index. Read only routing metadata.
    args = dict(
        FilterExpression=Attr("pk").begins_with("JOB#") & Attr("chatId").eq(chat),
        ProjectionExpression="pk,sk,chatId,maker",
        ConsistentRead=True,
    )
    t = table()
    while True:
        page = t.scan(**args)
        for item in page["Items"]:
            job = item["pk"][4:]
            if (
                item.get("maker") not in (None, "M#" + slug)
                or item["sk"] != "META"
                or not re.fullmatch(r"ribbon-(name|catalog)-[0-9a-f]{32}", job)
            ):
                continue
            s3.delete_object(Bucket=bucket_name(), Key=f"transcripts/{job}.json")
            t.delete_item(
                Key=dict(pk=item["pk"], sk="META"),
                ConditionExpression="chatId=:c",
                ExpressionAttributeValues={":c": chat},
            )
        if not page.get("LastEvaluatedKey"):
            break
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def purge(chat, state):
    slug = state["slug"]
    pk = "M#" + slug
    owner_key = dict(pk=f"CHAT#{chat}", sk="OWNER")
    profile_key = dict(pk=pk, sk="PROFILE")
    owner = db.get(**owner_key)
    finish = [
        db.op(
            "Delete",
            key(chat),
            "nonce=:n AND workerId=:w",
            {":n": state["nonce"], ":w": state["workerId"]},
        )
    ]
    s3 = boto3.client("s3")
    if slug:
        if not re.fullmatch("[a-z0-9-]{1,64}", slug) or not owner or owner.get("slug") != slug:
            raise ValueError("Ownership mismatch")
        profile = db.get(**profile_key)
        if not profile or profile.get("slug") != slug or profile.get("chatId") != chat:
            raise ValueError("Profile mismatch")
        # Hide the shop and block new reservations before enumerating orders.
        db.transact(
            [
                db.op("ConditionCheck", owner_key, "slug=:s", {":s": slug}),
                db.op(
                    "Update",
                    profile_key,
                    "chatId=:c",
                    {":c": chat, ":yes": True, ":no": False},
                    "SET resetting=:yes, live=:no",
                ),
            ]
        )
        flows = boto3.client("stepfunctions")
        for row in db.rows(pk, "O#"):
            clear_order(row, slug, flows)
        for folder in (
            "media/photos",
            "media/voice",
            "media/avatars",
            "media/welcome",
            "proofs",
            "marketing",
        ):
            purge_prefix(s3, f"{folder}/{slug}/")
        finish.extend(
            [
                db.op("Delete", owner_key, "slug=:s", {":s": slug}),
                db.op("Delete", profile_key, "chatId=:c AND resetting=:yes", {":c": chat, ":yes": True}),
            ]
        )
    elif owner:
        raise ValueError("Shop created after request")
    else:
        finish.append(db.op("ConditionCheck", owner_key, "attribute_not_exists(pk)"))
    clear_jobs(chat, slug, s3)
    purge_prefix(s3, f"media/voice/pending-{chat}/")
    # Keep both ownership records until cleanup succeeds, even after a partial failure.
    t = table()
    partitions = [(f"CHAT#{chat}", {"OWNER", "RESET"})]
    if slug:
        partitions.append((pk, {"PROFILE"}))
    with t.batch_writer() as batch:
        for partition, keep in partitions:
            for row in db.rows(partition):
                if row["sk"] not in keep:
                    batch.delete_item(Key=dict(pk=partition, sk=row["sk"]))
    db.transact(finish)


def lambda_handler(event, context):
    chat = str(event["chat"])
    if not re.fullmatch("[1-9][0-9]{0,19}", chat):
        return
    state = acquire(chat, event["nonce"])
    if not state:
        return
    try:
        purge(chat, state)
    except Exception as exc:
        logging.error("Reset incomplete (%s)", type(exc).__name__)
        table().update_item(
            Key=key(chat),
            UpdateExpression="SET #s=:f",
            ConditionExpression="workerId=:w",
            ExpressionAttributeNames={"#s": "stage"},
            ExpressionAttributeValues={":f": "failed", ":w": state["workerId"]},
        )
        message = "Reset is incomplete. Send /reset to retry the confirmed cleanup."
    else:
        message = "Your Ribbon data has been cleared. Send /start to create a new shop. Clear chat in Telegram separately if you want to remove the messages."
    try:
        tg.send_message(chat, message)
    except Exception as exc:
        logging.warning("Reset notification failed (%s)", type(exc).__name__)
