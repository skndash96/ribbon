"""Smoke-test AI services in the selected AWS region without modifying resources."""

import os
import struct
import sys
import zlib

import boto3

sys.path.insert(0, os.path.abspath("src"))
from common.aws import get_param  # noqa: E402


def tiny_png():
    """Create a small valid white PNG without Pillow."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    # Textract requires text to detect; draw a simple black 'I' glyph.
    rows = []
    for y in range(96):
        line = bytearray([255] * (3 * 256))
        if 20 <= y < 75:
            for x in range(30 if 27 <= y < 68 else 20, 50 if 27 <= y < 68 else 60):
                line[3*x:3*x+3] = b"\x00\x00\x00"
        rows.append(b"\x00" + line)
    header = struct.pack(">IIBBBBB", 256, 96, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b"")


def main():
    """Report individual success and failure for each service."""
    checks = {
        "Bedrock Converse": lambda: boto3.client("bedrock-runtime").converse(
            modelId=get_param("/ribbon/model_id"),
            messages=[{"role": "user", "content": [{"text": "Say hello."}]}],
            inferenceConfig={"maxTokens": 32},
        ),
        "Polly Aditi": lambda: check_aditi(),
        "Textract": lambda: boto3.client("textract").detect_document_text(Document={"Bytes": tiny_png()}),
    }
    failed = False
    for name, check in checks.items():
        try:
            check()
            print(f"PASS {name}")
        except Exception as exc:
            failed = True
            print(f"FAIL {name}: {type(exc).__name__}: {exc}")
    return 1 if failed else 0


def check_aditi():
    """Verify Hindi synthesis is available in the configured region."""
    voices = boto3.client("polly").describe_voices(LanguageCode="hi-IN", IncludeAdditionalLanguageCodes=True)
    assert any(voice["Id"] == "Aditi" for voice in voices["Voices"]), "Aditi voice unavailable"


if __name__ == "__main__":
    raise SystemExit(main())
