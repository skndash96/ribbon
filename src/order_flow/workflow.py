"""Step Functions task handlers. Execution history contains IDs, not buyer data."""

from common import db, tg
from common.aws import table
from order_flow import cards
from order_flow.finalize import transition


def lambda_handler(event, context):
    pk = "M#" + event["slug"]
    sk = "O#" + event["orderId"]
    order = db.get(pk, sk)
    profile = db.get(pk, "PROFILE")
    if not profile or profile.get("resetting") or not order:
        return
    action = event["action"]
    if action in ("proof", "dispatch"):
        field = "taskToken" if action == "proof" else "dispatchToken"
        table().update_item(
            Key=dict(pk=pk, sk=sk),
            UpdateExpression="SET #token=:t",
            ConditionExpression="#s=:s",
            ExpressionAttributeNames={"#token": field, "#s": "status"},
            ExpressionAttributeValues={
                ":s": "AWAITING_PROOF" if action == "proof" else "PAID",
                ":t": event["token"],
            },
        )
    elif action == "review":
        if order["status"] == "ANALYZING":
            transition(order, "ANALYZING", "AWAITING_MAKER", reviewToken=event["token"])
        elif order["status"] == "AWAITING_MAKER":
            table().update_item(
                Key=dict(pk=pk, sk=sk),
                UpdateExpression="SET reviewToken=:t",
                ExpressionAttributeValues={":t": event["token"]},
            )
    elif action == "paid":
        transition(order, "AWAITING_MAKER", "PAID")
        return
    elif action == "sent":
        if order["status"] in ("PAID", "PREPARING") and event["status"] in (
            "READY_FOR_PICKUP",
            "OUT_FOR_DELIVERY",
        ):
            transition(order, order["status"], event["status"])
    elif action == "reject":
        transition(order, "AWAITING_MAKER", "REJECTED")
    elif action in ("expire", "remind"):
        if action == "remind" and profile.get("chatId"):
            try:
                tg.send_message(
                    profile["chatId"], "Review window ended. Check the bank for any unmatched payment."
                )
            except Exception:
                pass
        transition(order, "AWAITING_PROOF" if action == "expire" else "AWAITING_MAKER", "EXPIRED")
    current = db.get(pk, sk)
    cards.notify(profile, current, photo=action == "review")
    if action == "dispatch" and profile.get("chatId"):
        try:
            tg.send_message(profile["chatId"], "<pre>" + tg.escape(cards.details(current)) + "</pre>")
        except Exception:
            pass
