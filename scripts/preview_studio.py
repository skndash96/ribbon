"""Render a local design proof sheet using the sample shop's licensed photographs."""

import argparse
import io
import sys
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from marketing.art import render, STYLES, font


def preview(out):
    out.mkdir(parents=True, exist_ok=True)
    images = [Image.open(ROOT / "web/assets" / f"ribbon{i}.webp") for i in (0, 1, 2, 4, 6, 7)]
    url = "https://main.d38rapce59zmsw.amplifyapp.com/"
    samples = [
        ("A slice for two", "Save the corner piece for me.", "Chocolate cake   /   ₹650"),
        ("After dinner", "A little chocolate for the table.", "Brownies   /   ₹320"),
        ("मिठास बाँटें", "इस बार कुछ मीठा हो जाए", "चॉकलेट केक   /   ₹650"),
        ("Tea at four", "The biscuits are ready.", "Cookies   /   ₹250"),
        ("The cookie tin", "One for you. One for later.", "Cookie box   /   ₹250"),
        ("Cake break", "Put the kettle on", "Chocolate cake   /   ₹650"),
    ]
    sheet = Image.new("RGB", (1560, 1056), "#fff9f0")
    for i, style in enumerate(STYLES):
        title, line, detail = samples[i]
        data = dict(
            brand="Sunita’s Kitchen",
            headline=title,
            line=line,
            detail=detail,
            cta="स्कैन करें" if i == 2 else "Scan to visit",
            url=url,
        )
        photos = [images[j] for j in [[0], [2], [0], [1], [1, 4], [0]][i]]
        for fmt in ("square", "story", "portrait"):
            raw = render(data, style, fmt, photos)
            (out / f"{style}-{fmt}.png").write_bytes(raw)
            if fmt == "square":
                thumb = Image.open(io.BytesIO(raw)).resize((480, 480), Image.Resampling.LANCZOS)
                sheet.paste(thumb, (36 + 504 * (i % 3), 36 + 504 * (i // 3)))
    sheet.save(out / "studio.jpg", quality=94)
    labeled = Image.new("RGB", (1020, 1520), "#fff9f0")
    for i, style in enumerate(STYLES):
        x, y = 36 + 504 * (i % 3), 36 + 504 * (i // 3)
        dx, dy = 20 + 500 * (i % 2), 20 + 500 * (i // 2)
        labeled.paste(sheet.crop((x, y, x + 480, y + 411)), (dx, dy))
        ImageDraw.Draw(labeled).text(
            (dx + 240, dy + 447),
            f"{i + 1}   /   {STYLES[style][0]}",
            anchor="mm",
            fill="#442127",
            font=font("dmsans", 32),
        )
    labeled.save(out / "styles.jpg", quality=90)
    data.update(detail="Cakes  /  Cookies  /  Brownies")
    (out / "shop-card.png").write_bytes(render(data, "sweet", "card", images[:3]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    preview(parser.parse_args().output)
