"""Conditional reservation release and manual bank review."""

from datetime import datetime, timezone
from common import db


def transition(order, expected, result):
    """Update order once, atomically returning inventory if necessary."""
    if not order or order["status"] != expected:
        return False
    pk = order["pk"]
    history = [dict(status=result, at=datetime.now(timezone.utc).isoformat())]
    ops = [
        db.op(
            "Update",
            dict(pk=pk, sk=order["sk"]),
            "#s=:old",
            {":new": result, ":old": expected, ":h": history},
            "SET #s=:new, statusHistory=list_append(statusHistory,:h)",
            {"#s": "status"},
        )
    ]
    if result in ("EXPIRED", "REJECTED"):
        qty = sum(i["qty"] for i in order["items"])
        ops.append(
            db.op(
                "Update",
                dict(pk=pk, sk="CAP#" + order["deliveryDate"]),
                "#u>=:q",
                {":q": qty},
                "SET #u=#u-:q",
                {"#u": "used"},
            )
        )
        for line in order["items"]:
            sk = "P#" + line["id"]
            if line["limited"] and db.get(pk, sk):
                ops.append(
                    db.op(
                        "Update",
                        dict(pk=pk, sk=sk),
                        "attribute_exists(#s)",
                        {":q": line["qty"], ":one": 1},
                        "ADD #s :q, rev :one",
                        {"#s": "stock"},
                    )
                )
    db.transact(ops)
    return True


def lambda_handler(event, context):
    """Release abandoned holds, without expiring submitted or accepted orders."""
    return transition(db.get("M#" + event["slug"], "O#" + event["orderId"]), "AWAITING_PROOF", "EXPIRED")
