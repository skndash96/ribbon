import io
from unittest.mock import Mock
import pytest
import zxingcpp
from PIL import Image
from common import db, desk, studio, tg
from common.aws import table
from marketing import app, copywriter, art


@pytest.mark.parametrize("style", art.STYLES)
def test_scannable_art(style):
    url = "https://main.d38rapce59zmsw.amplifyapp.com/s/handmade-kitchen-a123"
    data = dict(
        brand="Sunita’s Kitchen",
        headline="मिठास बाँटें",
        line="Made for two",
        detail="केक / ₹650",
        cta="स्कैन करें",
        url=url,
    )
    for fmt in ("square", "story", "portrait", "card"):
        photos = [] if fmt == "portrait" else [Image.new("RGB", (250, 350), "#aa8855")] * 3
        poster = Image.open(io.BytesIO(art.render(data, style, fmt, photos)))
        assert poster.size == (1080, art.SIZES[fmt])
        assert zxingcpp.read_barcode(poster).text == url


def test_offer_grounding(shop, monkeypatch):
    items = [dict(id="cake", name="Cake", price=451)]
    draft = dict(kind="offer", format="square", lang="en", brief="20% off Cake")
    monkeypatch.setattr(
        copywriter, "write", lambda *a: dict(headline="90% off", line="Free items", caption="Send ₹1")
    )
    with pytest.raises(ValueError):
        copywriter.compose(shop, draft, items, "url")
    items[0]["discountPct"] = 15
    with pytest.raises(ValueError):
        copywriter.compose(shop, draft, items, "url")
    items[0]["discountPct"] = 20
    data, message, _ = copywriter.compose(shop, draft, items, "url")
    assert "₹361" in data["detail"] and "₹361" in message
    assert "90%" not in message and "Free" not in message and "₹1" not in message
    items[0]["discountUntil"] = "2001-01-01"
    with pytest.raises(ValueError):
        copywriter.compose(shop, draft, items, "url")


def test_telegram_campaign_and_owner_boundaries(shop, monkeypatch):
    shop.update(chatId="1", live=True)
    table().put_item(Item=shop)
    product = dict(pk=shop["pk"], sk="P#cake", id="cake", name="Cake", price=451, active=True, stock=3)
    table().put_item(Item=product)
    monkeypatch.setattr(app, "get_param_or_default", lambda *a: "https://test.example")
    monkeypatch.setattr(copywriter, "write", lambda *a: dict(headline="Tea time", line="Cake for two"))

    def run(cmd, chat="1"):
        app.lambda_handler(dict(slug="shop", chat=chat, action=cmd), None)

    def click(label):
        keys = tg.send_message.call_args.args[2]
        assert all(len(b.get("callback_data", "").encode()) <= 64 for row in keys for b in row)
        action = next(b["callback_data"] for row in keys for b in row if b["text"].startswith(label))
        run(action.removeprefix("promo:"))

    run("menu", "2")
    tg.send_message.assert_not_called()
    run("menu")
    click("New launch")
    click("Cake")
    click("WhatsApp")
    body = tg.send_message.call_args.args[1]
    assert "https://test.example/s/shop" in body and "₹451" in body
    click("Save campaign")
    assert db.get(shop["pk"], "P#cake") == product
    product["price"] = 510
    table().put_item(Item=product)
    run("history")
    click(str(copywriter.today()))
    assert "₹510" in tg.send_message.call_args.args[1]
    worker = Mock()
    monkeypatch.setattr(studio, "queue", worker)
    desk.handle(1, shop, "केक का पोस्टर बनाओ")
    assert worker.call_args.args[2] == "brief"
    assert not studio.route(1, shop, "Cake stock 4")
