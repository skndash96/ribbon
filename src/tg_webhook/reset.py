"""Private-chat reset challenge. No callback or model output can authorize deletion."""

import json
import os
import time
from uuid import uuid4

import boto3
from botocore.exceptions import ClientError
from common import db, tg
from common.aws import table


def key(chat):
    return dict(pk=f"CHAT#{chat}", sk="RESET")


def active(state):
    return state and state["stage"] in ("queued", "working", "failed")


def owner(chat):
    row = db.get(f"CHAT#{chat}", "OWNER")
    if not row:
        return None
    profile = db.get("M#" + row["slug"], "PROFILE")
    if not profile or profile.get("slug") != row["slug"] or str(profile.get("chatId")) != str(chat):
        raise ValueError("Inconsistent shop owner")
    return profile


def begin(chat):
    profile = owner(chat)
    nonce = uuid4().hex[:16]
    slug = profile["slug"] if profile else ""
    if profile:
        count = sum(
            1
            for order in db.rows(profile["pk"], "O#")
            if order["status"] not in ("REJECTED", "EXPIRED", "COMPLETED")
        )
        warning = (
            f"Delete <b>{tg.escape(profile['name'])}</b> and start over?\n\n"
            "This permanently removes your shop, catalog, rules, orders, stored media, "
            "campaigns and drafts. Your shop and tracking links will stop working.\n"
            f"Open orders: {count}. Reset stops order workflows but does not refund payments."
        )
    else:
        warning = "Clear your unfinished setup, voice uploads and drafts so you can start over?"
    table().put_item(
        Item=dict(key(chat), nonce=nonce, slug=slug, stage="ask", ttl=int(time.time()) + 300),
        ConditionExpression="attribute_not_exists(pk) OR #s IN (:a,:t)",
        ExpressionAttributeNames={"#s": "stage"},
        ExpressionAttributeValues={":a": "ask", ":t": "type"},
    )
    tg.send_message(
        chat,
        warning + "\n\nTelegram chat history is separate. To keep your shop, use /restart.",
        [
            [
                dict(text="Reset everything", callback_data="reset:" + nonce + ":next"),
                dict(text="Cancel", callback_data="reset:" + nonce + ":cancel"),
            ]
        ],
    )


def transition(chat, state, stage):
    # Once authorized the lock must survive TTL expiry and worker retries.
    table().update_item(
        Key=key(chat),
        UpdateExpression="SET #s=:new" + (" REMOVE #ttl" if stage == "queued" else ""),
        ConditionExpression="nonce=:n AND #s=:old AND #ttl>:now",
        ExpressionAttributeNames={"#ttl": "ttl", "#s": "stage"},
        ExpressionAttributeValues={
            ":n": state["nonce"],
            ":old": state["stage"],
            ":new": stage,
            ":now": int(time.time()),
        },
    )


def dismiss(chat, state):
    table().delete_item(
        Key=key(chat),
        ConditionExpression="nonce=:n AND #s IN (:a,:t)",
        ExpressionAttributeNames={"#s": "stage"},
        ExpressionAttributeValues={":n": state["nonce"], ":a": "ask", ":t": "type"},
    )


def tap(chat, state, data):
    parts = data.split(":")
    if (
        not state
        or active(state)
        or state["ttl"] <= time.time()
        or len(parts) != 3
        or parts[1] != state["nonce"]
    ):
        return tg.send_message(chat, "That button is no longer valid. Use /reset for a fresh request.")
    if parts[2] == "cancel":
        dismiss(chat, state)
        return tg.send_message(chat, "Reset cancelled. Nothing was deleted.")
    if parts[2] == "next" and state["stage"] == "ask":
        transition(chat, state, "type")
    tg.send_message(
        chat,
        "Type exactly <b>RESET</b> within five minutes of the original request to permanently delete the data. /cancel keeps everything.",
    )


def enqueue(chat, state):
    boto3.client("lambda").invoke(
        FunctionName=os.environ["RESET_FUNCTION"],
        InvocationType="Event",
        Payload=json.dumps(dict(chat=str(chat), nonce=state["nonce"])).encode(),
    )


def restart(chat):
    """Discard temporary inputs only. Saved designs are under M#, not CHAT#."""
    pk = f"CHAT#{chat}"
    table().put_item(Item=dict(pk=pk, sk="RESTART", at=time.time_ns(), ttl=int(time.time()) + 86400))
    temporary = {"SETUP", "OPTIONS", "PROMO_INPUT", "PENDING", "DRAFT", "LAST_PHOTO", "DIALOG"}
    for row in db.rows(pk):
        if row["sk"] in temporary or row["sk"].startswith("PROMO#"):
            table().delete_item(Key=dict(pk=pk, sk=row["sk"]))


def handle(chat, state, text):
    """Return True for commands consumed by the reset protocol."""
    try:
        if active(state):
            if text == "/reset":
                enqueue(chat, state)
            tg.send_message(
                chat, "Your confirmed reset is in progress. I’ll let you know when it’s done."
            )
        elif text == "/reset":
            begin(chat)
        elif text == "/restart":
            if state:
                dismiss(chat, state)
            restart(chat)
            tg.send_message(chat, "Conversation cleared. Your saved shop and orders are unchanged.")
            return False
        elif text == "RESET":
            if not state or state["stage"] != "type" or state["ttl"] <= time.time():
                tg.send_message(chat, "Nothing deleted. Send /reset and tap Reset everything first.")
            else:
                transition(chat, state, "queued")
                enqueue(chat, state)
                tg.send_message(chat, "Reset confirmed. I’ll message you when you can start again.")
        elif state and text in ("/cancel", "/start"):
            dismiss(chat, state)
            if text == "/start":
                return False
            tg.send_message(chat, "Reset cancelled. Nothing was deleted.")
        elif state and state["ttl"] > time.time() and state["stage"] == "type":
            tg.send_message(chat, "Nothing deleted. Type exactly RESET or send /cancel.")
        else:
            return False
    except (ClientError, ValueError):
        tg.send_message(chat, "I couldn’t complete that request. Use /reset to check or retry.")
    return True
