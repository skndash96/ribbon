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

## Architecture

Sellers work in Telegram. Customers use a mobile storefront hosted on AWS Amplify. Both reach the same catalog and orders through Amazon API Gateway and AWS Lambda.

```mermaid
flowchart TB
    Seller["Seller · Telegram"] -->|Webhook| API["Amazon API Gateway"]
    Buyer["Customer · Browser"] -->|Loads storefront| Web["AWS Amplify"]
    Buyer -->|Catalog, checkout and tracking| API
    API -->|POST /tg| Bot["Telegram Lambda"]
    API -->|/store routes| Store["Store API Lambda"]
    Bot --> DB[("DynamoDB<br/>Shops, inventory and orders")]
    Store --> DB
    Bot --> Media[("Private S3<br/>Voice, photos and receipts")]
    Buyer -->|Signed media URLs from Store API| Media
    Store -->|Order reserved| Flow["AWS Step Functions<br/>Payment review and dispatch"]
```

### From a voice note to a published product

Voice and text enter the same conversation once transcription finishes. Amazon Bedrock interprets the request. Ribbon validates the proposed changes and asks for missing details before the seller decides what goes live.

```mermaid
sequenceDiagram
    actor Seller as Seller in Telegram
    participant Bot as Ribbon Lambdas
    participant Voice as Amazon Transcribe
    participant Events as EventBridge
    participant AI as Amazon Bedrock
    participant DB as DynamoDB
    alt Voice note
        Seller->>Bot: Send a voice note
        Bot->>Voice: Start transcription from private S3
        Voice-->>Events: Job completed
        Events-->>Bot: Resume with transcript from S3
    else Text
        Seller->>Bot: Send a message
    end
    Bot->>DB: Read catalog and current draft
    Bot->>AI: Interpret request in context
    AI-->>Bot: Proposed product details
    opt Missing details
        Bot-->>Seller: Ask a follow-up question
        Seller->>Bot: Supply a value or skip an optional field
    end
    Bot->>DB: Save validated draft
    Bot-->>Seller: Show review card
    Seller->>Bot: Tap Publish
    Bot->>DB: Commit reviewed changes atomically
    Bot-->>Seller: Return storefront link
```

**Ribbon Studio** runs in a separate Lambda. It reads published product details from DynamoDB, uses Bedrock for copy, and combines uploaded photos with prices and a shop QR code. It saves the rendered designs in private S3 and sends previews to Telegram.

### From checkout to dispatch

The Store API calculates prices and discounts on the server. One DynamoDB transaction reserves stock and daily capacity and creates the order. If any check fails, none of those writes take effect.

```mermaid
flowchart TB
    Reserved["Order reserved"] --> Wait["Step Functions waits for a payment screenshot"]
    Wait -->|Uploaded to S3| Check["Payment Lambda<br/>Textract and Bedrock read the screenshot"]
    Check --> Review{"Seller checks their bank<br/>and responds in Telegram"}
    Review -->|Money received| Paid["Record payment and notify seller"]
    Paid --> Dispatch["Seller marks ready for pickup or out for delivery"]
    Dispatch --> Status["Customer sees the updated order status"]
    Wait -->|No upload in 24 hours| Expire["Expire order"]
    Review -->|No decision in 12 hours| Expire
    Review -->|Not received| Reject["Reject order"]
    Expire --> Release["Restore stock and daily capacity"]
    Reject --> Release
```

The screenshot check flags discrepancies and reused payment references. **Only the seller can confirm receipt of funds.** See the [AWS SAM template](template.yaml) and [order state machine](statemachine/order_flow.asl.json) for the implementation.

## For developers

To explore the sample storefront locally, clone the repository and run:

```sh
python3 scripts/serve_web.py
```

Open [localhost:8456](http://127.0.0.1:8456/). The sample shop runs without AWS credentials.

[Deployment guide](docs/deployment.md) · [Asset credits](docs/assets.md)
