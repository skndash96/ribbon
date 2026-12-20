"""Minimal Telegram Bot API client; never log requests or response bodies."""

import html
import json
import os
import urllib.parse
import urllib.request
import uuid

from common.aws import get_param


def escape(value):
    """Escape user-provided text for Telegram HTML parse mode."""
    return html.escape(str(value), quote=False)


def _token():
    """Resolve the private Telegram token through SSM."""
    return get_param(os.environ.get("TG_TOKEN_PARAM", "/ribbon/telegram_token"))


def _request(method, fields=None, file=None):
    """Call Telegram with a bounded timeout and no sensitive diagnostics."""
    token = _token()
    url = f"https://api.telegram.org/bot{token}/{method}"
    if file:
        boundary = uuid.uuid4().hex
        body = b""
        for key, value in (fields or {}).items():
            body += f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
        field, content_type, payload, *names = file
        filename = names[0] if names else field + ".bin"
        body += (
            (
                f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
                f"Content-Type: {content_type}\r\n\r\n"
            ).encode()
            + payload
            + f"\r\n--{boundary}--\r\n".encode()
        )
        headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    else:
        body = urllib.parse.urlencode(fields or {}).encode()
        headers = {"Content-Type": "application/x-www-form-urlencoded"}
    with urllib.request.urlopen(
        urllib.request.Request(url, body, headers=headers), timeout=8
    ) as response:
        result = json.load(response)
    if not result.get("ok"):
        raise RuntimeError("Telegram API request failed")
    return result["result"]


def send_message(chat_id, text, keyboard=None):
    """Send a Telegram HTML message and an optional inline keyboard."""
    fields = {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
    if keyboard:
        fields["reply_markup"] = json.dumps({"inline_keyboard": keyboard})
    return _request("sendMessage", fields)


def edit_message_text(chat_id, message_id, text, keyboard=None):
    """Replace a previously sent card."""
    fields = {"chat_id": chat_id, "message_id": message_id, "text": text, "parse_mode": "HTML"}
    if keyboard:
        fields["reply_markup"] = json.dumps({"inline_keyboard": keyboard})
    return _request("editMessageText", fields)


def answer_callback(callback_id, text=None):
    """Acknowledge a Telegram button tap, including stale taps."""
    fields = {"callback_query_id": callback_id}
    if text:
        fields["text"] = text
    return _request("answerCallbackQuery", fields)


def send_audio(chat_id, audio_bytes, caption=None):
    """Upload an MP3 or Ogg audio clip as an audio message."""
    return _request(
        "sendAudio", {"chat_id": chat_id, "caption": caption or ""}, ("audio", "audio/mpeg", audio_bytes)
    )


def send_photo(chat_id, photo_bytes, caption=None, keyboard=None, filename=None):
    """Upload a photo to a Telegram chat."""
    fields = {"chat_id": chat_id, "caption": caption or "", "parse_mode": "HTML"}
    if keyboard:
        fields["reply_markup"] = json.dumps({"inline_keyboard": keyboard})
    png = photo_bytes.startswith(b"\x89PNG")
    return _request(
        "sendPhoto",
        fields,
        (
            "photo",
            "image/png" if png else "image/jpeg",
            photo_bytes,
            filename or ("payment.png" if png else "payment.jpg"),
        ),
    )


def send_design(chat_id, data, format_name):
    """Send the original PNG without Telegram photo compression."""
    return _request(
        "sendDocument",
        {"chat_id": chat_id},
        ("document", "image/png", data, f"ribbon-{format_name}.png"),
    )


def send_csv(chat_id, data, filename):
    """Send an in-memory UTF-8 spreadsheet only to its owner."""
    return _request("sendDocument", {"chat_id": chat_id}, ("document", "text/csv", data, filename))


def edit_caption(chat_id, message_id, caption, keyboard):
    """Refresh buttons without reuploading the payment image."""
    return _request(
        "editMessageCaption",
        dict(
            chat_id=chat_id,
            message_id=message_id,
            caption=caption,
            parse_mode="HTML",
            reply_markup=json.dumps({"inline_keyboard": keyboard}),
        ),
    )


def get_file_bytes(file_id):
    """Resolve a Telegram file id and download its contents."""
    info = _request("getFile", {"file_id": file_id})
    path = info["file_path"]
    if not path or ".." in path or path.startswith("/"):
        raise ValueError("Invalid Telegram file path")
    url = f"https://api.telegram.org/file/bot{_token()}/{urllib.parse.quote(path, safe='/')}"
    with urllib.request.urlopen(url, timeout=8) as response:
        return response.read(12 * 1024 * 1024 + 1)
