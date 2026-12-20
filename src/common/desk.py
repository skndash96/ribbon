"""Telegram catalog drafts: extract, disambiguate, review and commit once."""

import logging
import os
import time
from uuid import uuid4

import boto3
from botocore.exceptions import ClientError
from jsonschema import ValidationError

from common import db, tg, guide, pictures
from common.aws import table, bucket_name, get_param_or_default
from common.catalog import DEFAULTS, candidates, changed, effective_price, normalize, today
from common.extraction import interpret_message


def uid():
    return uuid4().hex[:12]


def button(label, data):
    return {"text": label, "callback_data": data}


def recent(chat, sk):
    row = db.get(f"CHAT#{chat}", sk)
    return row if row and row["ttl"] > time.time() else None


def products(profile):
    return list(db.rows(profile["pk"], "P#"))


def description(p):
    if not p:
        return "—"
    price = effective_price(p)
    sale = ""
    if price != p["price"]:
        sale = f" → ₹{price}" + (f" (-{p['discountPct']}%)" if "discountPct" in p else "")
    if p.get("discountUntil"):
        sale += " until " + p["discountUntil"]
    return (
        f"{tg.escape(p['name'])} · <b>₹{p['price']}</b>{sale} / {tg.escape(p.get('unit', 'each'))}"
        f" · stock {p.get('stock', 'unlimited')} · {'available' if p['active'] else 'hidden'}"
        f" · {pictures.label(p)}"
    )


def stock(chat, profile):
    items = products(profile)
    if not items:
        return tg.send_message(chat, "Send a product name and price first.")
    for start in range(0, len(items), 8):
        lines, keyboard = [], []
        for i, p in enumerate(items[start : start + 8], 1):
            lines.append(f"{i}. " + description(p))
            base = f"q:{p['id']}:{p.get('rev', 0)}:"
            keyboard.append(
                [
                    button(f"{i} · +1", base + "plus"),
                    button("−1", base + "minus"),
                    button("Off" if p["active"] else "On", base + "toggle"),
                ]
            )
        tg.send_message(chat, "\n\n".join(lines), keyboard)


def save(chat, d, mode):
    """Rotate callback IDs on every screen to invalidate stale buttons."""
    d.update(pk=f"CHAT#{chat}", sk="DRAFT", mode=mode, token=uid(), ttl=int(time.time()) + 600)
    table().put_item(Item=d)
    return lambda label, cmd: button(label, f"c:{d['token']}:{cmd}")


def preview(d):
    lines = []
    for pair in d["changes"].values():
        before, after = pair["before"], pair["after"]
        line = description(after) if after else "🗑 Delete"
        if before:
            line = description(before) + "\n→ " + line
        if after and after.get("desc"):
            line += "\n" + tg.escape(after["desc"])
        if after and after.get("sizes"):
            line += "\nSizes: " + tg.escape(", ".join(after["sizes"]))
        lines.append(line)
    old = d.get("oldRules", {})
    for key, value in d["rules"].items():
        if value != old.get(key):
            label = {
                "leadDays": "Lead time (days)",
                "dailyCapacity": "Daily capacity",
                "advancePercent": "Advance (%)",
                "closedDates": "Closed dates",
                "cutoffDate": "Order before",
                "deliveryArea": "Delivery area",
            }.get(key, key)

            def display(v):
                return tg.escape((", ".join(v) or "None") if isinstance(v, list) else v)

            lines.append(
                f"{label}: " + (f"{display(old[key])} → " if key in old else "") + display(value)
            )
    if d.get("sold"):
        lines.append(f"Today: {d['used']} → {d['rules']['dailyCapacity']} booked")
    if d["new"]:
        if not d["oldRules"]:
            lines.append(
                "No delivery area or cutoff unless shown. Customers can order on any date not marked closed."
            )
        lines.append(
            "No description, sizes or discount unless shown. You can accept these choices or fill in the rest below."
        )
    return (
        ("<b>Ready to publish?</b>" if d["new"] else "<b>Here’s what would change</b>")
        + "\n\n"
        + "\n\n".join(lines)
    )


def choose_item(chat, d, mode, items, question):
    d["options"] = [p["id"] for p in items]
    b = save(chat, d, mode)
    guide.options(
        chat, question, [[b(p["name"], str(i))] for i, p in enumerate(items)] + [[b("Cancel", "cancel")]]
    )


def review(chat, d):
    """Show precisely the snapshots that the transaction will apply."""
    editable = [v["after"] for v in d["changes"].values() if v["after"]]
    for p in editable:
        if "price" not in p:
            return request_price(chat, d, p)
    if d.get("photo") and editable:
        if len(editable) > 1:
            return choose_item(chat, d, "photo", editable, "📷 Which product is in the photo?")
        editable[0]["photoKey"] = d.pop("photo")
        editable[0].pop("placeholder", None)
    if d.pop("guided", False):
        d["questions"] = guide.missing(d)
        for key, pair in d["changes"].items():
            p = pair["after"]
            if (
                pair["before"]
                and p
                and (p.get("discountPct") or p.get("salePrice"))
                and not p.get("discountUntil")
                and any(p.get(k) != pair["before"].get(k) for k in ("discountPct", "salePrice"))
            ):
                d["questions"].append([key, "discountUntil"])
        if d["questions"]:
            return guide.ask(chat, d)
    b = save(chat, d, "review")
    keys = [
        [b("Publish" if d["new"] else "Apply all", "apply"), b("Cancel", "cancel")],
        [b("Redo", "redo")],
    ]
    if editable:
        keys[1].append(b("Edit price", "edit"))
        if any(not p.get("photoKey") for p in editable):
            keys.append([b("Choose sample images", "samples")])
    if d["new"] and guide.missing(d, True):
        keys.append([b("Walk me through the details", "details")])
    if any(p.get("placeholder") in pictures.SAMPLES for p in editable):
        base = get_param_or_default("/ribbon/web_url", "https://ribbon.example.com").rstrip("/")
        for asset in dict.fromkeys(p.get("placeholder") for p in editable):
            if asset in pictures.SAMPLES:
                keys.append(
                    [
                        dict(
                            text="Preview · "
                            + next(p["name"][:35] for p in editable if p.get("placeholder") == asset),
                            url=base + "/assets/" + asset,
                        )
                    ]
                )
    for part in preview(d).split("\n\n"):
        if len(part) > 4000:
            raise ValueError("Please split this into smaller updates.")
    text = preview(d)
    while len(text) > 4000:
        split = text.rfind("\n\n", 0, 4000)
        tg.send_message(chat, text[:split])
        text = text[split + 2 :]
    tg.send_message(chat, text, keys)


def request_price(chat, d, p):
    d["editing"] = p["id"]
    b = save(chat, d, "price")
    tg.send_message(
        chat, f"Price in whole rupees for <b>{tg.escape(p['name'])}</b>?", [[b("Cancel", "cancel")]]
    )


def prepare(chat, profile, data, items, photo=None, *, guided=False):
    """Resolve names locally, merge multiple operations per row, snapshot versions."""
    current = {p["id"]: p for p in items}
    old = db.get(profile["pk"], "RULES") or {}
    rules = {
        **DEFAULTS,
        **{k: v for k, v in old.items() if k not in ("pk", "sk", "rev")},
        **data.get("rules", {}),
    }
    d = dict(
        changes={},
        rules=rules,
        oldRules=old,
        new=bool(data.get("items")),
        danger=False,
        guided=guided,
        units=[],
        providedRules=list(data.get("rules", {})),
        theme=profile.get("theme", data.get("theme", "bakery-warm")),
        emoji=profile.get("shopEmoji", data.get("shopEmoji", "🛍️")),
    )
    original_photo = photo
    for item in data.get("items", []):
        id_ = uid()
        if item.get("unit"):
            d["units"].append(id_)
        row = dict(
            pk=profile["pk"],
            sk="P#" + id_,
            id=id_,
            name=item["name"].strip(),
            unit=item.get("unit", "each"),
            desc=item.get("description", ""),
            active=True,
        )
        row.update({k: item[k] for k in ("price", "stock", "sizes") if k in item})
        if "salePrice" in item or "discountPct" in item:
            if "price" in row:
                row = changed(row, {**item, "action": "set_discount"})
            else:
                raise ValueError("Send the regular price before applying a discount.")
        if photo and item.get("photo"):
            row["photoKey"] = photo
            photo = None
        d["changes"][id_] = {"before": None, "after": row}
        current[id_] = row
    if photo and d["new"]:
        d["photo"] = photo
    actions = data.get("actions", [])
    d["danger"] = sum(a["action"] == "disable" for a in actions) > 1
    for index, a in enumerate(actions):
        kind = a["action"]
        if kind == "set_rules":
            rules.update(a["rules"])
            continue
        if kind == "sold_out_today":
            cap = db.get(profile["pk"], "CAP#" + str(today())) or {}
            d.update(sold=str(today()), used=cap.get("used", 0))
            continue
        matches = candidates(a["target"], list(current.values()))
        if len(matches) != 1:
            options = matches or list(current.values())
            if not options:
                raise ValueError("No products yet. Send a name and price first.")
            return choose_item(
                chat,
                dict(data=data, index=index, sourcePhoto=original_photo),
                "pick",
                options,
                "Which product did you mean by “" + tg.escape(a["target"]) + "”?",
            )
        p = matches[0]
        key = p["id"]
        after = changed(p, a)
        d["changes"].setdefault(key, {"before": p})["after"] = after
        if after:
            current[key] = after
        else:
            d["danger"] = True
            del current[key]
    if len({normalize(p["name"]) for p in current.values()}) != len(current):
        name = next(
            p["name"]
            for p in current.values()
            if sum(normalize(q["name"]) == normalize(p["name"]) for q in current.values()) > 1
        )
        raise ValueError(
            f"You already sell {name}. Would you like to change its price, add a photo, or list a different size?"
        )
    if not d["changes"] and not d.get("sold") and not data.get("rules") and not actions:
        raise ValueError("Send a name and price first.")
    review(chat, d)


def handle(chat, profile, text):
    """Route typed input or a completed transcript; prices bypass AI."""
    from common import conversation

    if not text.strip():
        return tg.send_message(chat, "I couldn't hear that. Please resend or type it.")
    d = recent(chat, "DRAFT")
    if d and d["mode"] == "price" and text.strip().removeprefix("₹").strip().isdecimal():
        value = text.strip().removeprefix("₹").strip()
        p = d["changes"][d["editing"]]["after"]
        if not value.isdecimal() or len(value) > 7 or not p.get("salePrice", 0) < int(value) <= 1000000:
            return request_price(chat, d, p)
        p["price"] = int(value)
        return review(chat, d)
    items = products(profile)
    photo = recent(chat, "LAST_PHOTO")
    ctx = dict(profile=profile, products=items)
    try:
        request = conversation.turn(chat, profile, text, items, d, photo)
        if not isinstance(request, str) or not request:
            return
        if photo:
            ctx["image"] = (
                boto3.client("s3").get_object(Bucket=bucket_name(), Key=photo["key"])["Body"].read()
            )
        data = interpret_message(request, ctx)
        latest = recent(chat, "LAST_PHOTO")
        prepare(chat, profile, data, items, latest["key"] if latest else None, guided=True)
    except (ValidationError, KeyError, StopIteration, TypeError, ClientError) as e:
        logging.warning("Catalog extraction failed (%s)", type(e).__name__)
        tg.send_message(
            chat,
            "I couldn’t read that clearly. Nothing was changed. Are you asking about your shop or trying to update something?",
            conversation.home(),
        )
    except ValueError as e:
        tg.send_message(chat, tg.escape(str(e))[:300])


def attach(chat, key):
    """Associate a photo sent after the product message with the open review."""
    d = recent(chat, "DRAFT")
    if d and d["mode"] == "collect":
        return guide.advance(chat, d, photo=key)
    if d and d["mode"] in ("review", "price") and d["changes"]:
        d["photo"] = key
        review(chat, d)


def commit(chat, profile, d):
    """Consume the reviewed token and write the complete catalog diff atomically."""
    pk = profile["pk"]
    ops = [
        db.op(
            "Delete",
            dict(pk=d["pk"], sk="DRAFT"),
            "#token=:t AND #ttl>:now",
            {":t": d["token"], ":now": int(time.time())},
            names={"#token": "token", "#ttl": "ttl"},
        )
    ]
    old = d["oldRules"]
    rules = dict(d["rules"], pk=pk, sk="RULES", rev=old.get("rev", 0) + 1)
    ops.append(replace(old, rules))
    for pair in d["changes"].values():
        ops.append(replace(pair["before"], pair["after"]))
    if d["new"]:
        ops.append(
            db.op(
                "Update",
                dict(pk=pk, sk="PROFILE"),
                "attribute_exists(pk)",
                {":e": d["emoji"], ":t": d["theme"], ":yes": True},
                "SET shopEmoji=:e, theme=:t, live=:yes",
            )
        )
    if d.get("sold"):
        if str(today()) != d["sold"]:
            raise ValueError("The day changed. Please resend.")
        ops.append(
            db.op(
                "Update",
                dict(pk=pk, sk="CAP#" + d["sold"]),
                "attribute_not_exists(#u) OR #u=:u",
                {":u": d["used"], ":c": max(d["used"], rules["dailyCapacity"])},
                "SET #u=:c, cap=:c",
                {"#u": "used"},
            )
        )
    db.transact(ops)
    photo = recent(chat, "LAST_PHOTO")
    if photo and any((v["after"] or {}).get("photoKey") == photo["key"] for v in d["changes"].values()):
        table().delete_item(Key=dict(pk=d["pk"], sk="LAST_PHOTO"))
    base = get_param_or_default(
        os.environ.get("WEB_URL_PARAM", "/ribbon/web_url"), "https://ribbon.example.com"
    )
    text = "✅ बदलाव सेव हो गए!" if profile["lang"] == "hi" else "✅ Saved!"
    if profile.get("live") or d["new"]:
        text += "\n" + tg.escape(base.rstrip("/") + "/s/" + profile["slug"])
        if "ribbon.example.com" in base:
            text += "\nलिंक जल्द चालू होगा।" if profile["lang"] == "hi" else "\nLink activates shortly."
        else:
            text += "\nWhatsApp स्टेटस पर शेयर करें।" if profile["lang"] == "hi" else "\nYour shop is live."
    buttons = []
    if d["new"]:
        buttons.append([button("🎀 Create shop card", "promo:card"), button("Promote", "promo:menu")])
        text += "\nWould you like a card with a QR code, or a poster for your new products?"
    for change in d["changes"].values():
        before, after = change["before"], change["after"]
        if (
            before
            and before.get("stock") == 0
            and after
            and after.get("stock", 0) > 0
            and after["active"]
        ):
            buttons.append(
                [button("Back in stock · " + after["name"][:30], "promo:restock:" + after["id"])]
            )
            break
    tg.send_message(chat, text, buttons)


def replace(before, after):
    """Prevent draft writes from undoing concurrent stock reservations."""
    if not before:
        return db.op("Put", dict(after, rev=1), "attribute_not_exists(pk)")
    key = dict(pk=before["pk"], sk=before["sk"])
    cond = "attribute_exists(pk) AND attribute_not_exists(rev)"
    values = {}
    if "rev" in before:
        cond = "rev=:v"
        values[":v"] = before["rev"]
    return db.op(
        "Put" if after else "Delete",
        dict(after, rev=before.get("rev", 0) + 1) if after else key,
        cond,
        values,
    )


def callback(chat, profile, data):
    """Use short, per-chat review tokens; recheck expiry inside the transaction."""
    try:
        if data.startswith("q:"):
            _, key, rev, op = data.split(":")
            p = db.get(profile["pk"], "P#" + key)
            if not p or str(p.get("rev", 0)) != rev:
                return stock(chat, profile)
            a = dict(action="add_stock", target=p["name"], delta=1 if op == "plus" else -1)
            if op == "toggle":
                a["action"] = "disable" if p["active"] else "enable"
            return prepare(chat, profile, dict(actions=[a]), [p])
        _, token, cmd = data.split(":")
        d = recent(chat, "DRAFT")
        if not d or d["token"] != token:
            return tg.send_message(chat, "That card expired or was replaced. Use the latest card.")
        mode = d["mode"]
        if cmd in ("cancel", "redo"):
            table().delete_item(
                Key=dict(pk=d["pk"], sk="DRAFT"),
                ConditionExpression="#t=:t",
                ExpressionAttributeNames={"#t": "token"},
                ExpressionAttributeValues={":t": token},
            )
            return tg.send_message(
                chat, "Cancelled." if cmd == "cancel" else "Send a new voice note or message."
            )
        if mode == "collect":
            if cmd in ("defaults", "skip"):
                return guide.advance(chat, d, "use defaults" if cmd == "defaults" else "skip")
            if cmd.startswith("opt") and cmd[3:].isdigit():
                choices = guide.FIELDS[d["questions"][0][1]][1]
                if int(cmd[3:]) < len(choices):
                    return guide.advance(chat, d, choices[int(cmd[3:])])
            return
        if cmd == "details" and mode == "review":
            d["questions"] = guide.missing(d, True)
            return guide.ask(chat, d)
        if cmd == "samples" and mode == "review":
            for pair in d["changes"].values():
                p = pair["after"]
                if p and not p.get("photoKey"):
                    p["placeholder"] = pictures.sample(p["name"])
            return review(chat, d)
        if cmd == "apply" and mode == "review" and d["danger"]:
            b = save(chat, d, "danger")
            return tg.send_message(
                chat,
                "Confirm deletion or bulk disabling?",
                [[b("Yes, apply", "yes"), b("Cancel", "cancel")]],
            )
        if (cmd == "apply" and mode == "review") or (cmd == "yes" and mode == "danger"):
            return commit(chat, profile, d)
        if cmd == "edit" and mode == "review":
            return choose_item(
                chat,
                d,
                "edit",
                [v["after"] for v in d["changes"].values() if v["after"]],
                "Which price?",
            )
        if cmd.isdecimal() and mode in ("edit", "pick", "photo"):
            table().delete_item(Key=dict(pk=d["pk"], sk="OPTIONS"))
            key = d["options"][int(cmd)]
            if mode == "pick":
                p = db.get(profile["pk"], "P#" + key)
                if not p:
                    raise ValueError("Please send the product name again.")
                d["data"]["actions"][d["index"]]["target"] = p["name"]
                return prepare(chat, profile, d["data"], products(profile), d.get("sourcePhoto"))
            p = d["changes"][key]["after"]
            if mode == "edit":
                return request_price(chat, d, p)
            p["photoKey"] = d.pop("photo")
            return review(chat, d)
    except ClientError:
        tg.send_message(chat, "Catalog changed or card expired. Check /stock and resend.")
    except ValueError as exc:
        tg.send_message(chat, tg.escape(str(exc)))
