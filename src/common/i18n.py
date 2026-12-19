"""Short maker-facing messages with English fallback."""

TEXT = {
    "en": {
        "choose_language": "🎀 Welcome to Ribbon! Choose your language:",
        "shop_name": "What is your shop name? Send it as text or a short voice note.",
        "upi": "Send your UPI ID (for example, name@upi).",
        "ready": "Your shop is ready! Send a voice note or text about your products.",
        "received": "Got it! Catalog creation is coming soon.",
        "saved_voice": "Voice note received.",
        "saved_photo": "Photo received.",
        "welcome_next": "Send a voice note to play on your storefront.",
        "avatar_next": "Send a photo to use as your shop avatar.",
        "welcome_saved": "Welcome audio saved.",
        "avatar_saved": "Shop avatar saved.",
        "existing": "Welcome back to your shop!",
        "invalid_upi": "That doesn't look like a UPI ID. Please send something like name@upi.",
        "failed": "Something went wrong. Please try again.",
    },
    "hi": {
        "choose_language": "🎀 Ribbon में आपका स्वागत है! अपनी भाषा चुनें:",
        "shop_name": "अपनी दुकान का नाम लिखें या छोटा वॉइस नोट भेजें।",
        "upi": "अपनी UPI ID भेजें (जैसे name@upi)।",
        "ready": "आपकी दुकान तैयार है! अपने प्रोडक्ट के बारे में बोलें या लिखें।",
        "received": "समझ गया! कैटलॉग जल्द तैयार होगा।",
        "saved_voice": "वॉइस नोट मिल गया।",
        "saved_photo": "फोटो मिल गया।",
        "welcome_next": "दुकान पर चलाने के लिए वॉइस नोट भेजें।",
        "avatar_next": "दुकान की फोटो भेजें।",
        "welcome_saved": "स्वागत ऑडियो सेव हो गया।",
        "avatar_saved": "दुकान की फोटो सेव हो गई।",
        "existing": "आपकी दुकान में फिर से स्वागत है!",
        "invalid_upi": "UPI ID सही नहीं लग रही। name@upi जैसा भेजें।",
        "failed": "कुछ गड़बड़ हुई। फिर से कोशिश करें।",
    },
}


def msg(lang, key):
    """Translate a message or fall back to English."""
    return TEXT.get(lang, TEXT["en"]).get(key, TEXT["en"][key])
