# Ribbon

A voice-first order desk for home sellers. A maker talks to a Telegram bot to build a storefront; customers place orders subject to capacity and stock constraints. **Screenshots are not proof of payment.** The maker checks their bank and manually confirms or rejects the order.

## Try Ribbon

- [Open the sample bakery](https://main.d38rapce59zmsw.amplifyapp.com/) — an interactive preview with sample data. This route never submits orders or payments.
- [Open the maker bot](https://t.me/ribbon_chatbot) and send `/start`. Register a name and UPI ID. `/welcome` records a greeting; `/avatar` sets the shop portrait.
- Send a photo with a caption or a voice note up to 60 seconds: “Chocolate cake ₹500 each, stock 8. Two days’ notice, 10 units a day, 50% advance.” Verify every field, correct prices or redo, then tap **Publish**. The bot returns your own shop link.
- Use `/stock` for quick controls, or say “Chocolate cake ka stock 5 kar do” or “20 percent off chocolate cake until 25 December”. Only the latest review card works, for ten minutes. Delete and bulk disable require a second confirmation.
- Customers choose an IST date, add items, enter their contact details, pay by UPI and send a JPG or PNG up to 5 MB. The status page refreshes every five seconds.

## How it works

```mermaid
flowchart LR
  Telegram --> Gateway[API Gateway] --> Bot[Webhook Lambda]
  Bot --> S3 --> Transcribe --> EventBridge --> Transcript[Transcript Lambda]
  Bot --> AI[Bedrock Converse]
  Bot --> Studio[Marketing Lambda]
  Transcript --> Studio
  Studio --> AI
  Studio --> S3
  Studio --> Telegram
  Transcript --> AI
  AI --> Draft[Review in Telegram] --> DB[(DynamoDB)]
  Amplify --> Gateway --> API[Store API Lambda] --> DB
  API --> SF[Step Functions] --> Review[Textract + Bedrock pre-check]
  Review --> Maker[Bank review in Telegram] --> Dispatch[Dispatch and tracking]
  SF --> Expiry[Release abandoned holds]
  API --> S3
  API --> Telegram
```

The catalog and checkout share integer-rupee pricing. Defaults shown on the initial draft are 20 units per day, no lead time, and a 100% advance. Cutoff dates are exclusive; discount end dates are inclusive. Stock is unlimited when absent. Checkout validates the catalog revision, reserves daily capacity and stock, and creates the order in one transaction. Retrying with the same request ID returns the same reservation. Abandoned orders expire after 24 hours. Rejection returns inventory; submitted proofs await a human bank check.

## Managing a shop

- `/restart` clears conversation state, unsaved drafts and temporary campaign previews while keeping the registered shop, products, orders and saved campaigns.
- `/reset` in a private chat starts a five-minute deletion request. Tap **Reset everything**, then type `RESET` exactly. `/cancel` backs out before confirmation. After confirmation, the shop closes, order workflows stop, and Ribbon removes the maker and chat records, linked uploads, proofs and campaign files. No refunds are issued. Wait for the completion message, then use `/start`. If interrupted, `/reset` resumes the authorized cleanup.
- Telegram history, links saved on customers’ devices, and AWS backup and execution-history retention are separate. Old transcripts without a remaining job record expire via the bucket lifecycle.

- Ask “What do I sell?” to read the current catalog, or “Add images of your choice to my catalog” to preview sample pictures. Uploaded photos take priority; selected example photographs are labeled on the storefront. Products without matching sample photos can use illustrated covers.
- Start with just a product name. Ribbon asks for missing details by text or voice. **Skip** leaves an optional answer out or keeps its displayed default; **Review defaults** jumps to the review card. **Walk me through the details** covers stock, description, sizes, discounts and first-shop delivery rules. The maker must still confirm the card.
- You can ask a question while a draft is open. Drafts expire after ten minutes; `/cancel` clears pending input. Settings, promotions, order selection and CSV menus also accept text choices. Bank decisions still require a tap.
- `/settings` controls the illustrated or uploaded avatar, greeting, voice, fulfilment, language, theme, UPI type, payee name and ordering rules. `/contact` publishes a business number for calls, WhatsApp or both only if enabled. Supplier fulfilment is manual.
- Customers can return through **My orders** on the same browser, or copy the private tracking link. Anyone with the link can see order items and payment progress. Contact details of buyers, payment images and bank review notes stay off the status page.
- The payment page offers a UPI app link, QR, copyable ID and a short order reference. After upload, Textract and Bedrock check the image and Ribbon looks for reused payment references. **Even a green result requires a bank check.** The maker has 12 hours to review a submitted screenshot before the reservation is released. Reconcile any late transfers directly.
- `/orders` reopens Telegram order cards. Confirm or reject, start preparation, mark pickup or dispatch, add an optional tracking ID or HTTPS link, record a remaining balance and mark completion. WhatsApp buttons open a draft for manual sending.
- `/summary` shows revenue, pending payments, balances, capacity, low stock and delivery queues. Export CSV for today, 7 days, 30 days or all orders (IST).

The sample uses Polly audio. Real stores display the maker’s own uploaded audio and photos. The interface supports English and Hindi; maker-facing translations are partial.

## Ribbon Studio

![Six sample shop designs](src/marketing/styles.jpg)

After publication, Ribbon offers to prepare a digital shop card. Use `/share` to make another. `/promote` opens the campaign menu; try a voice note or `/promote Make a Christmas story for my chocolate cake`. Choose an available item or live discount, then a format and design. English, Hindi and Roman Hinglish are supported. Review the copy and use **Download HD PNG** to post an image manually; the WhatsApp button shares text and a clean `/s/<slug>` link.

Bedrock drafts the wording. Catalog prices, live discounts, capacity and QR destinations come from Ribbon. Campaigns do not change prices. A monogram replaces missing photography. Edit the headline or caption, try another design, or save the campaign. Previews are interactive for 24 hours. `/campaigns` reopens saved designs with refreshed catalog data; private S3 renders expire after 30 days.

Run `python scripts/preview_studio.py /tmp/opencode/ribbon-posters` to generate all 18 sample layouts, a shop card and the design chooser without calling AWS. The sample QR codes point to the demo bakery.

## Development

Requires Python 3.12, AWS SAM and an AWS account in `ap-south-1`.

```sh
python3.12 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
sam validate --lint
sam build
```

Run `python3 scripts/serve_web.py` for a local preview at `http://127.0.0.1:8456/`.
Published storefronts use `/s/<slug>`. Amplify serves `store.html` at that path,
and old `store.html?slug=...` links still open the same shop.
For optional browser checks, install `playwright` and run `playwright install chromium`, then `python scripts/browser_smoke.py`.
With AWS credentials, `python scripts/replay_message.py` and `python scripts/replay_transcript.py transcript.txt` call Bedrock without publishing. `python scripts/oversell_test.py` creates isolated synthetic test shops, reservations and Standard executions on the deployed stack.

During signup, tap **Help me find an idea**, describe your interests, or give a
shop name. Tap a suggested name to continue to UPI, or use `/name My Shop`
to skip brainstorming. Ribbon keeps the last five exchanges in temporary setup
state, removed on signup. The UPI step is handled outside Bedrock.

To deploy (requires credentials and explicit approval):

```sh
sam deploy --guided --stack-name ribbon --region ap-south-1 --capabilities CAPABILITY_IAM
.venv/bin/python scripts/publish_web.py
```

Never commit Telegram credentials. Configure SSM parameters `/ribbon/telegram_token` and `/ribbon/telegram_secret` as SecureString, `/ribbon/model_id` as String, and optionally `/ribbon/web_url`. See `docs/deployment.md`.
