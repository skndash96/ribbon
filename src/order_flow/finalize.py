"""Conditional reservation release and manual bank review."""

from datetime import datetime, timezone
from common import db


def transition(order, expected, result, **fields):
    """Update order once, atomically returning inventory if necessary."""
    if not order or order["status"] != expected:
        return False
    pk = order["pk"]
    if result in ("EXPIRED", "REJECTED"):
        fields["paymentStatus"] = result
    elif result == "PAID":
        fields.setdefault("amountReceived", order["expectedPay"])
        fields.setdefault(
            "paymentStatus", "PAID" if fields["amountReceived"] == order["total"] else "PARTIALLY_PAID"
        )
    history = [dict(status=result, at=datetime.now(timezone.utc).isoformat())]
    values = {":new": result, ":old": expected, ":h": history}
    names = {"#s": "status"}
    updates = ["#s=:new", "statusHistory=list_append(statusHistory,:h)"]
    for i, (name, value) in enumerate(fields.items()):
        names[f"#f{i}"] = name
        values[f":f{i}"] = value
        updates.append(f"#f{i}=:f{i}")
    ops = [
        db.op(
            "Update",
            dict(pk=pk, sk=order["sk"]),
            "#s=:old",
            values,
            "SET "
            + ", ".join(updates)
            + " REMOVE "
            + ", ".join(
                k
                for k in ("taskToken", "reviewToken", "dispatchToken")
                if k not in fields and not (result == "PREPARING" and k == "dispatchToken")
            ),
            names,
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
            if line["limited"] and "stock" in (db.get(pk, sk) or {}):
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
