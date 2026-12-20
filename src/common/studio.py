"""Route Telegram messages and completed voice transcripts to one marketing worker."""

import json
import re
import time
import boto3
from common import db, tg

INTENT = re.compile(
    r"\b(poster|promote|promotion|promotional|visiting card|business card|flyer|insta(?:gram)?|whats\s?app|story|greeting|advertise|caption|marketing)\b|पोस्टर|प्रचार|व्हाट्स|इंस्टाग्राम|बधाई|स्टोरी",
    re.I,
)


def queue(chat, profile, action, text=""):
    if not profile.get("live"):
        return tg.send_message(chat, "Publish your first product before sharing your shop.")
    event = dict(
        chat=str(chat), slug=profile["slug"], action=action, text=text[:600], started=time.time_ns()
    )
    boto3.client("lambda").invoke(
        FunctionName="ribbon-marketing", InvocationType="Event", Payload=json.dumps(event).encode()
    )


def route(chat, profile, text):
    command, _, prompt = text.strip().partition(" ")
    if command in ("/promote", "/share", "/campaigns"):
        action = {"/share": "card", "/campaigns": "history", "/promote": "brief" if prompt else "menu"}[
            command
        ]
        queue(chat, profile, action, prompt)
        return True
    if not profile.get("live") or text.startswith("/"):
        return False
    pending = db.get(f"CHAT#{chat}", "PROMO_INPUT")
    if pending and pending["ttl"] > time.time():
        queue(chat, profile, pending["action"], text)
    elif INTENT.search(text):
        queue(chat, profile, "brief", text)
    else:
        return False
    return True
