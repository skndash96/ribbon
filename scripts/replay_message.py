"""Render a real Bedrock catalog proposal without touching a live chat."""

import os
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
os.environ.setdefault("AWS_DEFAULT_REGION", "ap-south-1")
from common import desk


def replay(text, existing=True):
    p = dict(name="Test Bakery", pk="M#sample", lang="en")
    products = (
        [dict(name="Chocolate Cake", id="cake", stock=10, price=600, active=True)] if existing else []
    )
    data = desk.interpret_message(text, dict(profile=p, products=products))
    with (
        patch.object(desk.db, "get", return_value=None),
        patch.object(desk, "save", return_value=desk.button),
        patch.object(desk.tg, "send_message", side_effect=lambda _, body, *args: print(body)),
    ):
        desk.prepare(0, p, data, products)


if __name__ == "__main__":
    for message in sys.argv[1:] or [
        "chocolate cake ka stock 5 kar do",
        "Give chocolate cake a 20 percent discount until 25 December",
        "rename chocolate cake to Dark Cake",
    ]:
        replay(message)
