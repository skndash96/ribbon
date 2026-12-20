"""Telegram routes tested with stubbed I/O (no network or AWS calls)."""

import json
from unittest.mock import Mock

import pytest
from botocore.exceptions import ClientError

from tg_webhook import app
from on_transcript import app as transcript_app


class MemoryTable:
    """Small fake for the subset of DynamoDB used in maker setup."""

    def __init__(self):
        self.items = {}

    def get_item(self, Key, **kwargs):
        item = self.items.get((Key["pk"], Key["sk"]))
        return {"Item": item} if item else {}

    def put_item(self, Item, ConditionExpression=None):
        key = (Item["pk"], Item["sk"])
        if ConditionExpression and key in self.items:
            raise ClientError({"Error": {"Code": "ConditionalCheckFailedException", "Message": "duplicate"}}, "PutItem")
        self.items[key] = Item

    def delete_item(self, Key):
        self.items.pop((Key["pk"], Key["sk"]), None)

    def update_item(self, Key, ExpressionAttributeValues, **kwargs):
        key = (Key["pk"], Key["sk"])
        if "ExpressionAttributeNames" in kwargs:
            for alias,name in kwargs["ExpressionAttributeNames"].items():
                self.items[key][name]=ExpressionAttributeValues[alias.replace("#k",":v")]
            return
        field = "avatarKey" if "avatarKey" in kwargs["UpdateExpression"] else "welcomeVoiceKey"
        self.items[key][field] = ExpressionAttributeValues[":k"]

    def query(self, **kwargs):
        # Return no indexed profiles to exercise the strongly consistent fallback.
        return {"Items": []}


@pytest.fixture
def bot(monkeypatch):
    """Give each test an isolated table and Telegram transport."""
    data = MemoryTable()
    send = Mock()
    answer = Mock()
    monkeypatch.setattr(app, "table", lambda: data)
    monkeypatch.setattr(app.settings, "table", lambda: data)
    monkeypatch.setattr(app.tg, "send_message", send)
    monkeypatch.setattr(app.tg, "answer_callback", answer)
    monkeypatch.setattr(app, "get_param", lambda name: "webhook-secret")
    monkeypatch.setattr(app, "get_param_or_default", lambda name, default: default)
    monkeypatch.setattr(app, "_save_media", lambda *args: "media/test")
    monkeypatch.setattr(app, "_begin_name_transcription", Mock())
    monkeypatch.setattr(app, "catalog_voice", Mock())
    monkeypatch.setattr(app.desk, "attach", Mock())
    monkeypatch.setattr(app, "brainstorm", Mock(side_effect=lambda lang, history, text, ideas: ("Nice!", [text])))
    monkeypatch.setenv("TABLE", "test-table")
    return data, send, answer


def webhook(update, secret="webhook-secret"):
    """Send a sample Telegram HTTP API v2 event."""
    return app.lambda_handler({"headers": {"X-Telegram-Bot-Api-Secret-Token": secret},
                               "body": json.dumps(update)}, None)


def message(text=None, **extra):
    """Construct a private message update."""
    return {"message": {"chat": {"id": 100, "type": "private"}, **({"text": text} if text else {}), **extra}}


def callback(data):
    """Construct a button press."""
    return {"callback_query": {"id": "press-1", "data": data, "message": {"chat": {"id": 100}}}}


def pick_first(send):
    """Tap the first suggestion on the latest Telegram card."""
    webhook(callback(send.call_args.args[2][0][0]["callback_data"]))


def enrolled(bot):
    """Create a maker profile without calling real AWS."""
    data, _, _ = bot
    profile = {"pk": "M#sunita-ab12", "sk": "PROFILE", "slug": "sunita-ab12",
               "name": "Sunita <Kitchen>", "lang": "hi", "chatId": "100", "upiVpa": "sunita@upi"}
    data.put_item(Item=profile)
    data.put_item(Item={"pk": "CHAT#100", "sk": "OWNER", "slug": profile["slug"]})
    return profile


def test_invalid_webhook_secret_rejected_before_table_access(bot):
    assert webhook(message("/start"), "wrong")["statusCode"] == 401
    assert not bot[0].items


def test_start_and_language_button(bot):
    data, send, answer = bot
    assert webhook(message("/start"))["statusCode"] == 200
    assert data.get_item(Key={"pk": "CHAT#100", "sk": "SETUP"})["Item"]["stage"] == "language"
    assert len(send.call_args.args[2]) == 6
    assert webhook(callback("lang:hi"))["statusCode"] == 200
    answer.assert_called_once_with("press-1")
    assert data.get_item(Key={"pk": "CHAT#100", "sk": "SETUP"})["Item"]["lang"] == "hi"


def test_text_name_and_upi(bot, monkeypatch):
    data, send, _ = bot
    webhook(message("/start"))
    webhook(callback("lang:en"))
    webhook(message("Sunita's Kitchen"))
    pick_first(send)
    webhook(message("bad upi"))
    assert data.get_item(Key={"pk": "CHAT#100", "sk": "SETUP"})["Item"]["stage"] == "upi"

    class Client:
        def transact_write_items(self, TransactItems):
            from boto3.dynamodb.types import TypeDeserializer
            de = TypeDeserializer()
            for write in TransactItems:
                item = {k: de.deserialize(v) for k, v in write["Put"]["Item"].items()}
                data.put_item(Item=item, ConditionExpression="attribute_not_exists(pk)")

    monkeypatch.setattr(app.boto3, "client", lambda service: Client())
    webhook(message("sunita@upi"))
    owners = [item for item in data.items.values() if item["sk"] == "OWNER"]
    assert len(owners) == 1
    assert "ribbon.example.com" in send.call_args.args[1]
    webhook(message("/start"))
    assert "Welcome back" in send.call_args.args[1]
    assert "&lt;Kitchen&gt;" not in send.call_args.args[1]  # name is Sunita's Kitchen


def test_returning_maker_start_and_isolated_chat(bot):
    _, send, _ = bot
    enrolled(bot)
    webhook(message("/start"))
    assert "Sunita &lt;Kitchen&gt;" in send.call_args.args[1]
    assert webhook({"message": {"chat": {"id": 200, "type": "private"}, "text": "/start"}})["statusCode"] == 200
    assert "Choose your language" in send.call_args.args[1]


def test_voice_setup_then_transcript(bot):
    data, send, _ = bot
    app._set_setup(100, "name", lang="hi")
    webhook(message(voice={"file_id": "voice-file"}))
    assert data.items[("CHAT#100", "SETUP")]["stage"] == "name_voice"
    app._begin_name_transcription.assert_called_once()
    app.complete_name(100, "मेरी दुकान", data.items[("CHAT#100", "SETUP")]["job"])
    pick_first(send)
    assert data.items[("CHAT#100", "SETUP")]["name"] == "मेरी दुकान"
    assert "UPI" in send.call_args.args[1]


def test_photo_welcome_and_avatar_routes(bot):
    data, send, _ = bot
    profile = enrolled(bot)
    webhook(message(photo=[{"file_id": "photo-file"}]))
    assert send.call_args.args[1] == app.msg("hi", "saved_photo")
    assert data.items[("CHAT#100", "LAST_PHOTO")]["key"] == "media/test"
    webhook(message("/avatar"))
    webhook(message(photo=[{"file_id": "avatar-file"}]))
    assert data.items[(profile["pk"], "PROFILE")]["avatarKey"] == "media/test"
    webhook(message("/welcome"))
    webhook(message(voice={"file_id": "welcome-file"}))
    assert data.items[(profile["pk"], "PROFILE")]["welcomeVoiceKey"] == "media/test"


def test_onboarded_text_and_voice(bot, monkeypatch):
    enrolled(bot)
    route = Mock()
    monkeypatch.setattr(app, "route_text", route)
    webhook(message("stock 5"))
    route.assert_called_once_with(100, "stock 5")
    webhook(message(voice={"file_id": "product-voice"}))
    app.catalog_voice.assert_called_once()
    assert bot[1].call_args.args[1] == app.msg("hi", "saved_voice")


def test_duplicate_update_id_is_ignored(bot):
    update = {"update_id": 29, **message("/start")}
    webhook(update)
    webhook(update)
    assert bot[1].call_count == 1


def test_deployed_webhook_dispatches_asynchronously(bot, monkeypatch):
    """The public request schedules processing without waiting for Telegram I/O."""
    worker = Mock()
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "ribbon-tg-webhook")
    monkeypatch.setattr(app.boto3, "client", lambda service: worker)
    assert webhook(message("/start"))["statusCode"] == 200
    assert bot[1].call_count == 0
    assert worker.invoke.call_args.kwargs["InvocationType"] == "Event"
    payload = json.loads(worker.invoke.call_args.kwargs["Payload"])
    assert payload["_ribbon_internal"]["message"]["text"] == "/start"
    app.lambda_handler(payload, None)
    assert bot[1].call_count == 1


def test_unexpected_callback_is_still_answered(bot):
    webhook(callback("bogus"))
    bot[2].assert_called_once_with("press-1")


def test_setup_voice_event_completion(bot, monkeypatch):
    """A completed transcription advances voice-name setup."""
    data, send, _ = bot
    app._set_setup(100, "name_voice", lang="en", job="ribbon-name-1")
    data.put_item(Item={"pk": "JOB#ribbon-name-1", "sk": "META",
                        "chatId": "100", "kind": "setup_name"})
    monkeypatch.setattr(transcript_app, "table", lambda: data)
    monkeypatch.setattr(transcript_app, "bucket_name", lambda: "mock-bucket")
    fake = Mock()
    fake.get_object.return_value = {"Body": __import__("io").BytesIO(
        json.dumps({"results": {"transcripts": [{"transcript": "Meena Knits"}]}}).encode())}
    monkeypatch.setattr(transcript_app.boto3, "client", lambda name: fake)
    result = transcript_app.lambda_handler({"detail": {
        "TranscriptionJobName": "ribbon-name-1", "TranscriptionJobStatus": "COMPLETED"}}, None)
    assert result["status"] == "completed"
    pick_first(send)
    assert data.items[("CHAT#100", "SETUP")]["name"] == "Meena Knits"
    assert "UPI" in send.call_args.args[1]


def test_failed_setup_voice_requests_retry(bot, monkeypatch):
    """A failed Transcribe job cannot leave a maker stuck in name_voice."""
    data, send, _ = bot
    app._set_setup(100, "name_voice", lang="en", job="ribbon-name-2")
    data.put_item(Item={"pk": "JOB#ribbon-name-2", "sk": "META",
                        "chatId": "100", "kind": "setup_name"})
    monkeypatch.setattr(transcript_app, "table", lambda: data)
    transcript_app.lambda_handler({"detail": {
        "TranscriptionJobName": "ribbon-name-2", "TranscriptionJobStatus": "FAILED"}}, None)
    assert data.items[("CHAT#100", "SETUP")]["stage"] == "name"
    assert "shop name" in send.call_args.args[1]


def test_ideas_then_voice_refinement_and_stale_button(bot):
    data, send, _ = bot
    app.brainstorm.side_effect = [("What do you enjoy?", []), ("Try these", ["Bakes & Co"]),
                                  ("More playful?", ["Crumb Club", "Cookie Crew"])]
    webhook(message("/start"))
    assert "AI shop assistant" in send.call_args.args[1]
    webhook(callback("lang:en"))
    webhook(callback("ideas"))
    webhook(message("I bake cookies"))
    old = send.call_args.args[2][0][0]["callback_data"]
    webhook(message(voice={"file_id": "more"}))
    key = ("CHAT#100", "SETUP")
    app.complete_name(100, "More playful", data.items[key]["job"])
    assert app.brainstorm.call_args.args[1][-1]["user"] == "I bake cookies"
    webhook(callback(old))
    assert data.items[key]["stage"] == "name"
    pick_first(send)
    assert data.items[key]["name"] == "Crumb Club"
    webhook(callback("rethink"))
    assert data.items[key]["stage"] == "name"


def test_model_outage_has_direct_name_path(bot):
    data, send, _ = bot
    app._set_setup(100, "name", lang="en")
    app.brainstorm.side_effect = TimeoutError()
    webhook(message("I have no clue"))
    assert "/name" in send.call_args.args[1]
    webhook(message("/name My Store"))
    assert data.items[("CHAT#100", "SETUP")]["name"] == "My Store"
    assert app.brainstorm.call_count == 1
