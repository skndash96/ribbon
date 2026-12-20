"""A fixed sample library; maker uploads always take priority."""

import re

SAMPLES = {
    "ribbon0.webp": r"chocolate.*cake|truffle.*cake|चॉकलेट.*केक",
    "ribbon2.webp": r"brownie|ब्राउनी",
    "ribbon11.webp": r"chocolate.*cupcake|chocolate.*muffin",
    "ribbon7.webp": r"cupcakes?|muffins?|कपकेक",
    "ribbon6.webp": r"cookies?|biscuits?|कुकी|बिस्किट",
    "ribbon4.webp": r"pastry|pastries|layer cake|पेस्ट्री",
    "ribbon1.webp": r"choco.*(cookie|biscuit)",
    "ribbon10.webp": r"pink.*cupcake",
    "plant.svg": r"plant|succulent|nursery|पौध",
    "parcel.svg": r".",
}


def sample(name):
    # Prefer specific descriptions to general category matches.
    for key in ("ribbon11.webp", "ribbon10.webp", "ribbon7.webp", "ribbon1.webp", *SAMPLES):
        if re.search(SAMPLES[key], name, re.I):
            return key
    return "parcel.svg"


def label(p):
    if p.get("photoKey"):
        return "your photo"
    key = p.get("placeholder")
    if key in SAMPLES:
        return "sample photo" if key.endswith(".webp") else "illustration"
    return "no image" if key == "none" else "no photo yet"
