"""Transcribe EventBridge handler for asynchronous setup voice notes."""

import json
import logging

import boto3

from common.aws import bucket_name, table
from tg_webhook.app import complete_name

LOG = logging.getLogger(__name__)


def lambda_handler(event, context):
    """Resume maker setup after a voice name is transcribed."""
    detail = event.get("detail", {})
    job = detail.get("TranscriptionJobName", "")
    record = table().get_item(Key={"pk": f"JOB#{job}", "sk": "META"}).get("Item")
    if not record or record.get("kind") != "setup_name":
        return {"status": "ignored"}
    chat_id = record["chatId"]
    if detail.get("TranscriptionJobStatus") == "FAILED":
        complete_name(chat_id, "", job)
        return {"status": "failed"}
    if detail.get("TranscriptionJobStatus") != "COMPLETED":
        return {"status": "ignored"}
    response = boto3.client("s3").get_object(Bucket=bucket_name(), Key=f"transcripts/{job}.json")
    transcript = json.load(response["Body"])
    results = transcript.get("results", {}).get("transcripts", [])
    complete_name(chat_id, results[0].get("transcript", "") if results else "", job)
    return {"status": "completed"}
