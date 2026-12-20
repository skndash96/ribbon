"""Transcribe EventBridge handler for asynchronous setup voice notes."""

import json
import logging

import boto3

from common.aws import bucket_name, table
from common import desk, db, tg
from tg_webhook.app import complete_name

LOG = logging.getLogger(__name__)


def lambda_handler(event, context):
    """Resume maker setup after a voice name is transcribed."""
    detail = event.get("detail", {})
    job = detail.get("TranscriptionJobName", "")
    record = table().get_item(Key={"pk": f"JOB#{job}", "sk": "META"}).get("Item")
    if not record or record.get("kind") not in ("setup_name", "catalog"):
        return {"status": "ignored"}
    chat_id = record["chatId"]

    def interrupted():
        pk = f"CHAT#{chat_id}"
        lock = table().get_item(Key=dict(pk=pk, sk="RESET"), ConsistentRead=True).get("Item", {})
        marker = table().get_item(Key=dict(pk=pk, sk="RESTART"), ConsistentRead=True).get("Item", {})
        return lock.get("stage") in ("queued", "working", "failed") or marker.get("at", 0) > record.get(
            "started", 0
        )

    if interrupted():
        return {"status": "ignored"}
    if detail.get("TranscriptionJobStatus") == "FAILED":
        if record["kind"] == "catalog":
            tg.send_message(chat_id, "I couldn't transcribe that. Please resend or type it.")
        else:
            complete_name(chat_id, "", job)
        return {"status": "failed"}
    if detail.get("TranscriptionJobStatus") != "COMPLETED":
        return {"status": "ignored"}
    response = boto3.client("s3").get_object(Bucket=bucket_name(), Key=f"transcripts/{job}.json")
    transcript = json.load(response["Body"])
    results = transcript.get("results", {}).get("transcripts", [])
    text = results[0].get("transcript", "") if results else ""
    if record["kind"] == "catalog":
        profile = db.get(record["maker"], "PROFILE")
        if profile and str(profile["chatId"]) == str(chat_id):
            desk.handle(chat_id, profile, text)
    else:
        complete_name(chat_id, text, job)
    return {"status": "completed"}
