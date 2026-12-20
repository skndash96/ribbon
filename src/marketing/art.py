"""Print-size art direction. All coordinates are in a 1080px editorial grid."""

import io
import math
import re
from functools import lru_cache
from html import escape
from pathlib import Path

import qrcode
import resvg_py
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageFilter

FONTS = Path(__file__).with_name("fonts")
SIZES = {"square": 1080, "portrait": 1350, "story": 1920, "card": 1080}
STYLES = {
    "sweet": ("Sweetheart", "#fff2df", "#850f32", "#ed9bac", "yesevaone"),
    "luxe": ("After dark", "#211414", "#fff4de", "#edcb93", "fraunces"),
    "festive": ("Celebration", "#21245b", "#fff4d1", "#ff9567", "yesevaone"),
    "garden": ("Botanical", "#f0efcf", "#163e30", "#98ae67", "fraunces"),
    "film": ("Polaroid", "#f7d856", "#242025", "#ec402a", "fraunces"),
    "bold": ("Bold drop", "#ff5427", "#1b1719", "#fff263", "anton"),
}
DEFAULT_STYLE = {
    "bakery-warm": "film",
    "festive-berry": "sweet",
    "botanical-green": "garden",
    "craft-pastel": "festive",
}


@lru_cache(96)
def font(face, size):
    return ImageFont.truetype(str(FONTS / (face + ".ttf")), size)


def lettering(text, face, size, color):
    """Shape Indic text using Rustybuzz even on Lambda without system FriBidi."""
    if re.search(r"[\u0900-\u097f]", text):
        svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="5000" height="{size * 3}">
        <text x="10" y="{size * 2}" font-family="Noto Sans Devanagari" font-size="{size}" fill="{color}">{escape(text)}</text></svg>'''
        raw = resvg_py.svg_to_bytes(
            svg_string=svg, skip_system_fonts=True, font_files=[str(FONTS / "notosansdevanagari.ttf")]
        )
        img = Image.open(io.BytesIO(raw)).convert("RGBA")
    else:
        f = font(face, size)
        l, t, r, b = f.getbbox(text)
        img = Image.new("RGBA", (max(1, r - l + 8), max(1, b - t + 8)))
        ImageDraw.Draw(img).text((4 - l, 4 - t), text, font=f, fill=color)
    return img.crop(img.getbbox())


def fit(img, w, h):
    if img.width > w or img.height > h:
        img.thumbnail((int(w), int(h)), Image.Resampling.LANCZOS)
    return img


def flower(draw, x, y, r, ink, n=8, inner=0.46):
    pts = []
    for i in range(n * 2):
        a = i * math.pi / n
        d = r if i % 2 == 0 else r * inner
        pts.append((x + d * math.cos(a), y + d * math.sin(a)))
    draw.polygon(pts, fill=ink)


def render(data, style, fmt, photos, avatar=None):
    """Compose from catalog photography; use letterpress initials for a photo-free shop."""
    h = SIZES[fmt]
    _, paper, ink, accent, display = STYLES[style]
    canvas = Image.new("RGB", (1080, h), paper)
    d = ImageDraw.Draw(canvas)
    top = 168 if fmt == "story" else 0
    bottom = h - (208 if fmt == "story" else 0)
    foot = bottom - 218
    title = data["headline"]
    sub = data["line"]
    brand = data["brand"]

    def text(value, x, y, width, height, face="dmsans", color=ink, align="center", angle=0):
        value = " ".join(value.split())
        if not value:
            return
        art = fit(lettering(value, face, min(182, int(height * 1.38)), color), width, height)
        if angle:
            art = art.rotate(angle, Image.Resampling.BICUBIC, expand=True)
        canvas.paste(
            art, (round(x - art.width / 2 if align == "center" else x), round(y - art.height / 2)), art
        )

    def photo(box, shape="round", radius=0, angle=0, index=0):
        x, y, w, ph = box
        if photos:
            pic = ImageOps.fit(photos[index % len(photos)], (w, ph), method=Image.Resampling.LANCZOS)
        else:
            pic = Image.new("RGB", (w, ph), accent)
            g = ImageDraw.Draw(pic)
            for i in range(9, 0, -1):
                r = i * ph // 9
                g.ellipse((w // 2 - r, ph // 2 - r, w // 2 + r, ph // 2 + r), outline=ink, width=2)
            flower(g, w // 2, ph // 2, min(ph, w) * 0.43, paper, 18, 0.82)
            initial = fit(lettering(brand[:1].upper(), "fraunces", 230, ink), w * 0.45, ph * 0.45)
            pic.paste(initial, ((w - initial.width) // 2, (ph - initial.height) // 2), initial)
        mask = Image.new("L", (w, ph))
        g = ImageDraw.Draw(mask)
        if shape == "oval":
            g.ellipse((0, 0, w - 1, ph - 1), fill=255)
        else:
            g.rounded_rectangle((0, 0, w - 1, ph - 1), radius, fill=255)
            if shape == "arch":
                g.rectangle((0, ph // 2, w, ph), fill=255)
        pic.putalpha(mask)
        if shape == "print":
            mount = Image.new("RGBA", (w + 40, ph + 78), "#fffdf5")
            mount.paste(pic, (20, 20))
            pic = mount.rotate(angle, Image.Resampling.BICUBIC, expand=True)
            x -= (pic.width - w) // 2
            y -= (pic.height - ph) // 2
            shadow = pic.getchannel("A").filter(ImageFilter.GaussianBlur(12)).point(lambda a: a // 4)
            canvas.paste("#392620", (x + 7, y + 13, x + 7 + pic.width, y + 13 + pic.height), shadow)
        canvas.paste(pic, (x, y), pic)

    if fmt == "card":
        # A reusable counter card: keep the QR large enough to scan in print.
        d.rounded_rectangle((32, 32, 1047, 1047), 42, outline=ink, width=3)
        d.line((80, 137, 1000, 137), fill=ink, width=2)
        text(brand, 540, 235, 914, 124, display)
        count = max(1, min(3, len(photos)))
        w = (916 - (count - 1) * 18) // count
        for i in range(count):
            photo((82 + i * (w + 18), 340, w, 369), "arch", min(w // 2, 174), index=i)
        text(data["detail"], 540, 768, 897, 43)
        d.line((80, 817, 1000, 817), fill=ink, width=2)
        text(data["cta"], 96, 891, 550, 53, align="left")
        text(data["url"].split("://")[-1].rstrip("/"), 96, 964, 645, 29, align="left")
    elif style == "sweet":
        for x in range(0, 1080, 60):
            d.rectangle((x, 0, x + 30, h), fill="#ffdfd9")
        for y in range(0, h, 60):
            d.rectangle((0, y, 1080, y + 30), fill="#ffdfd9")
            for x in range(0, 1080, 60):
                d.rectangle((x, y, x + 30, y + 30), fill="#facacd")
        d.rectangle((52, top + 40, 1028, bottom - 40), fill=paper)
        for x in range(76, 1020, 58):
            for y in (top + 43, bottom - 43):
                d.ellipse((x - 29, y - 29, x + 29, y + 29), fill=paper)
        for y in range(top + 68, bottom - 40, 54):
            for x in (52, 1028):
                d.ellipse((x - 27, y - 27, x + 27, y + 27), fill=paper)
        text(title, 540, top + 183, 875, 100, display)
        photo((98, top + 266, 884, foot - top - 310), radius=70)
        for x in (107, 973):
            flower(d, x, top + 274, 51, ink, 12, 0.77)
            flower(d, x, top + 274, 31, paper, 4, 0.29)
        text(sub, 540, foot - 9, 858, 32, "fraunces")
    elif style == "luxe":
        photo((0, 0, 1080, h))
        fade = Image.new("L", (1, h))
        fade.putdata(
            [
                int(225 * max(0.09, 1 - min(max(0, y - top) / 380, max(0, foot - y) / 470)))
                for y in range(h)
            ]
        )
        canvas.paste(paper, (0, 0, 1080, h), fade.resize((1080, h)))
        d.rectangle((38, top + 32, 1041, bottom - 32), outline=accent, width=2)
        text(title, 540, foot - 144, 920, 130, display)
        text(sub, 540, foot - 44, 870, 30, color=accent)
        for x in (38, 1041):
            flower(d, x, foot - 105, 22, accent, 4, 0.25)
    elif style == "festive":
        for x, y, r in [
            (50, top + 262, 94),
            (1030, top + 262, 94),
            (19, foot - 46, 122),
            (1047, foot - 46, 124),
        ]:
            for i in range(32):
                a = i * math.pi / 16
                d.line(
                    [(x + math.cos(a) * l, y + math.sin(a) * l) for l in (24, r if i % 2 else r * 0.74)],
                    fill=accent,
                    width=4,
                )
        text(title, 540, top + 184, 805, 107, display)
        ph = foot - top - 314
        d.rounded_rectangle((130, top + 247, 950, foot - 57), radius=min(410, ph // 2), fill=accent)
        d.rectangle((130, top + 258 + ph // 2, 950, foot - 57), fill=accent)
        photo((142, top + 259, 796, ph - 14), "arch", min(398, ph // 2))
        for x in (77, 1003):
            for j in range(3):
                flower(d, x, top + 395 + j * 84, 28 if j == 1 else 14, ink, 4, 0.25)
        text(sub, 540, foot - 13, 780, 33, color=accent)
    elif style == "garden":
        text(title, 540, top + 184, 926, 112, display)
        ph = foot - top - 314
        d.ellipse((92, top + 244, 988, top + 276 + ph), outline=ink, width=2)
        photo((110, top + 260, 860, ph), "oval")
        for side in (-1, 1):
            for i in range(7):
                a = i * 0.112 + 0.14
                x = 540 + side * 473 * math.cos(a)
                y = top + 260 + ph / 2 + side * (ph / 2 + 42) * math.sin(a)
                leaf = Image.new("RGBA", (54, 95))
                ImageDraw.Draw(leaf).ellipse((5, 3, 48, 90), fill=ink if i % 2 else accent)
                leaf = leaf.rotate(60 - i * 8, expand=True)
                canvas.paste(leaf, (int(x - leaf.width / 2), int(y - leaf.height / 2)), leaf)
        text(sub, 540, foot - 7, 810, 33)
    elif style == "film":
        text(title, 540, top + 180, 892, 110, display, angle=3)
        ph = foot - top - 445
        if len(photos) > 1:
            photo((92, top + 326, 439, ph), "print", angle=7)
            photo((550, top + 324, 434, ph), "print", angle=-6, index=1)
        else:
            photo((143, top + 320, 794, ph), "print", angle=4)
        for x in (239, 830):
            tape = Image.new("RGBA", (170, 49), (255, 244, 195, 206)).rotate(
                10 if x == 239 else -11, expand=True
            )
            canvas.paste(tape, (x - 85, top + 272), tape)
        text(sub, 540, foot - 11, 845, 32, angle=-2)
        d.arc((317, foot + 13, 707, foot + 46), 185, 344, fill=accent, width=6)
    else:
        text(title.upper(), 540, top + 207, 972, 162, display)
        photo((54, top + 318, 972, foot - top - 355))
        d.rectangle((53, foot - 88, 1026, foot - 23), fill=accent)
        text(sub.upper(), 540, foot - 56, 905, 34)
        flower(d, 937, top + 364, 88, accent, 18, 0.82)
        text(brand[0].upper(), 937, top + 364, 74, 66, "fraunces")

    # Masthead and QR lockup stay inside the story application chrome.
    if avatar:
        portrait = ImageOps.fit(avatar, (66, 66))
        mask = Image.new("L", (66, 66))
        ImageDraw.Draw(mask).ellipse((0, 0, 65, 65), fill=255)
        canvas.paste(portrait, (92, top + 49), mask)
    else:
        flower(d, 125, top + 81, 22, ink, 8, 0.42)
    text(
        "ribbon" if fmt == "card" else brand,
        540,
        top + 80,
        706,
        38,
        "fraunces" if fmt == "card" else "dmsans",
    )
    flower(d, 955, top + 81, 22, ink, 8, 0.42)
    if fmt != "card":
        d.line((94, foot + 27, 986, foot + 27), fill=ink, width=2)
    qr = qrcode.QRCode(border=4, box_size=1, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(data["url"])
    qr.make(fit=True)
    code = qr.make_image().convert("RGB")
    size = code.width * ((204 if fmt == "card" else 156) // code.width)
    cx, cy = (895, 929) if fmt == "card" else (907, foot + 113)
    canvas.paste(code.resize((size, size), Image.Resampling.NEAREST), (cx - size // 2, cy - size // 2))
    if fmt != "card":
        text(data["detail"], 96, foot + 86, 701, 49, align="left")
        text(data["cta"], 96, foot + 150, 550, 28, align="left")
        text("ribbon", 737, foot + 149, 128, 29, "fraunces")
    buf = io.BytesIO()
    canvas.save(buf, "PNG")
    return buf.getvalue()
