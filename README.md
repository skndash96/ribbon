Built for [Winter Hacks by WeMakeDevs × AWS Builder Center](https://www.wemakedevs.org/aws/winter).

# <img src="web/assets/bow.svg" width="38" alt=""> Ribbon

**Run your home business from Telegram. Give customers one link to order.**

Ribbon is a voice-first shop assistant for home sellers in India. Tell Ribbon what you make, how much it costs, and how many orders you can take. It builds a mobile storefront where customers can choose a delivery date, pay by UPI, and track their order without installing Telegram.

**[Start your shop on Telegram](https://t.me/ribbon_chatbot?start=shop)** · **[Try the sample bakery](https://main.d38rapce59zmsw.amplifyapp.com/)**

[![Sunita’s Kitchen on mobile: browse the collection, view a 500 g chocolate truffle cake, and review the ₹325 advance on a ₹650 order.](docs/storefront.jpg)](https://main.d38rapce59zmsw.amplifyapp.com/)

The sample bakery lets you try checkout without placing a real order or sending money.

## Open your shop with a voice note

Open [@ribbon_chatbot](https://t.me/ribbon_chatbot), send `/start`, and choose a language. Give your shop a name or ask Ribbon for ideas. Add the UPI ID where you want to receive payments.

Then send a voice note or type a message:

> I make chocolate truffle cakes. ₹650 for half a kilo. I can bake eight a day, need two days’ notice, and take 50% in advance.

You can also start with just **“Chocolate cake.”** Ribbon asks for missing details one at a time. Send a photo, choose a labeled sample image, or leave the photo out. You can skip optional questions and review the defaults before you publish.

Tap **Publish** to get your shop link. Share it in a WhatsApp group, add it to your Instagram bio, or put it on a printed card. The link stays the same when you update your catalog.

## Keep the shop up to date

Use the same Telegram chat throughout the day. You can ask about your catalog while editing a product, then return to the draft.

| Say or type | What Ribbon does |
| --- | --- |
| “What do I sell right now?” | Lists saved products, prices, stock, and availability. |
| “Chocolate cake ka stock 5 kar do.” | Shows the current stock and the proposed change to five. |
| “Give brownies 10% off.” | Asks when the offer should end. You can leave it open-ended. |
| “Show me today’s orders.” | Opens the delivery queue so you can pick an order. |
| “Make an Instagram story for my chocolate cake.” | Opens Ribbon Studio with your product details. |

Catalog changes wait for your approval. Deleting a product takes a second confirmation.

## From checkout to delivery

**Take only the orders you can fulfil.** Customers choose from dates that fit your preparation time, closing dates, and daily limit. Ribbon reserves stock and daily capacity together at checkout. If two customers try to buy the last cake, only one can reserve it.

**Collect an advance or the full amount.** On a ₹650 cake with a 50% advance, the customer sees ₹325 due at checkout. They can open a UPI app, scan a QR code, or copy your UPI ID, then upload a payment screenshot.

**Check your bank before you accept.** Ribbon flags possible issues such as a mismatched amount or a reused transaction reference. A screenshot cannot prove that money arrived. Check your bank app, then confirm or reject the payment in Telegram.

**Keep customers updated.** Mark an order as in preparation, ready for pickup, or out for delivery. Add a tracking link if you have one. Customers see updates on their private order page, and you can record the remaining ₹325 when you collect it.

For a daily overview, send `/summary` to see revenue, pending payments, outstanding balances, low stock, and upcoming deliveries. Export orders as a CSV for your records.

## Share your work with Ribbon Studio

Turn your product photos into posts, stories, and shop cards with a QR code that opens your storefront. Studio pulls prices and active discounts from your catalog, so you can try different designs without changing what customers pay.

![Six Ribbon Studio layouts showing different ways to feature product photos, prices, and shop branding.](src/marketing/styles.jpg)

Choose English, Hindi, or Hinglish, edit the caption, and download an HD image to post yourself. Save a design to reuse it with current prices later.

## Quick reference

| In Telegram | Use it to |
| --- | --- |
| `/settings` | Change your shop theme, greeting, contact options, UPI details, or ordering rules. |
| `/stock` | Review prices and availability. |
| `/orders` | Review payments and manage fulfilment. |
| `/share` · `/promote` · `/campaigns` | Create a shop card, design a promotion, or reopen saved work. |
| `/cancel` | Cancel the current action. |
| `/restart` | Clear the conversation and unsaved drafts while keeping your shop and orders. |
| `/reset` | Permanently delete your shop and orders after two confirmations. This does not issue refunds or clear Telegram history. |

## For developers

Ribbon uses Python 3.12 and AWS SAM. Amazon Transcribe turns voice notes into text, and Amazon Bedrock interprets requests. Lambda validates changes and calculates prices. DynamoDB transactions reserve inventory, while Step Functions coordinates payment review and reservation expiry.

To explore the sample storefront locally, clone the repository and run:

```sh
python3 scripts/serve_web.py
```

Open [localhost:8456](http://127.0.0.1:8456/). The sample shop runs without AWS credentials.

[Deployment guide](docs/deployment.md) · [Asset credits](docs/assets.md)
