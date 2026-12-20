"""Short maker-facing messages with English fallback."""

TEXT = {
    "en": {
        "choose_language": "🎀 Hi, I’m Ribbon, your AI shop assistant!\n\nI can help you figure out what to sell, pick a name and set up your shop by voice or text. Already have a business? We can start there too.\n\nChoose your language:",
        "shop_name": "What do you enjoy making? Tell me in a voice note or a message. If you already have a shop name, you can just send that.",
        "ideas": "💡 Help me find an idea",
        "brainstorm": "I’m not sure what to sell. Help me get started.",
        "fallback": "I’m having trouble brainstorming right now. You could try a small batch of cookies, handmade cards or gift wrapping. Tell me what sounds fun, or send /name followed by your shop name.",
        "upi": "Where should customers pay you? Send just your UPI ID (like name@upi), never a PIN or OTP.",
        "rethink": "Try other names",
        "confirm": "Tap a name to use it, or tell me what you’d change.",
        "ready": "Your shop is set up. What would you like to sell first? Just tell me the name. I’ll ask for anything else I need, and you’ll see a preview before it goes live.",
        "catalog_help": "Send a voice note, text or a captioned photo. Try “Add brownies ₹300 per box, stock 6” or “Set cake stock to 5”.\n\n/stock · Prices and availability\n/avatar · Shop photo\n/welcome · Record your greeting",
        "saved_voice": "Voice note received.",
        "saved_photo": "I have your photo. What’s the product called? You can also pick an existing item below.",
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
        "shop_name": "आपको क्या बनाना पसंद है? लिखें या वॉइस नोट भेजें। दुकान का नाम पहले से तय है तो सीधे नाम भी भेज सकते हैं।",
        "ideas": "💡 कुछ आइडिया बताओ",
        "brainstorm": "मुझे समझ नहीं आ रहा कि क्या बेचूँ। शुरुआत कैसे करूँ?",
        "fallback": "अभी मुझे नए आइडिया सोचने में दिक्कत हो रही है। कुकीज़, हाथ से बने कार्ड या गिफ़्ट पैकिंग कैसी रहेगी? अपनी पसंद बताएं या /name के बाद दुकान का नाम लिखें।",
        "upi": "ग्राहक आपको पैसे कहाँ भेजें? सिर्फ़ अपनी UPI ID भेजें (जैसे name@upi), PIN या OTP कभी नहीं।",
        "rethink": "कुछ और नाम सोचें",
        "confirm": "नाम चुनने के लिए उस पर टैप करें या बताएं कि क्या बदलना है।",
        "ready": "दुकान तैयार है। आप सबसे पहले क्या बेचना चाहेंगे? बस नाम बताइए। बाकी जानकारी मैं एक-एक करके पूछूँगा।",
        "catalog_help": "फोटो, वॉइस नोट या मैसेज भेजें। जैसे “केक का स्टॉक 5 कर दो”।\n\n/stock · कीमत और स्टॉक\n/avatar · दुकान की फोटो\n/welcome · स्वागत संदेश",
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
    result = TEXT.get(lang, TEXT["en"]).get(key, TEXT["en"][key])
    if key == "catalog_help":
        result += "\n/settings · Shop preferences\n/summary · Dashboard and CSV\n/orders · Review orders\n/promote · Marketing studio\n/share · Shop card\n/campaigns · Saved designs"
        result += (
            "\n/restart · Clear this conversation, keep my shop\n/reset · Delete my shop and start over"
        )
    return result
