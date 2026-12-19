# Ribbon

Voice-first order desk for home sellers in India. Hackathon deadline: 20 Dec 2026, midnight IST. Ship a working demo before optional features.

## Stack
AWS SAM, Python 3.12 Lambda, HTTP API, DynamoDB single table, private S3, Step Functions Standard, EventBridge, Transcribe, Bedrock Converse, Textract, Polly, SSM Parameter Store, Telegram webhook, static web storefront. Region ap-south-1. No additional databases, servers, VPC or frontend frameworks.

## Product and tenancy
One store per Telegram user. Maker voice or text creates a draft catalog and later manages stock, availability, prices, discounts and rules. Publish requires confirmation. Checkout enforces lead time, cutoff, daily capacity and stock atomically. Payment screenshots are only pre-checked; the maker confirms payment in their bank app. Dispatch and customer status follow.

## Data
Single DynamoDB table `pk`, `sk`; GSI1 `gsi1pk`, `gsi1sk`; TTL `ttl`.
Maker `M#<slug>/PROFILE` indexed by `CHAT#<chatId>`; products `M#<slug>/P#<id>`; rules `M#<slug>/RULES`; capacity `M#<slug>/CAP#<date>`; orders `M#<slug>/O#<id>`; drafts and pending input `CHAT#<chatId>/DRAFT|PENDING`. Slugs never change.

## Rules
- Never hardcode or log tokens, model IDs, phones or addresses. Read `/ribbon/telegram_token`, `/ribbon/telegram_secret`, `/ribbon/model_id` from SSM, cached; optional `/ribbon/web_url` defaults to `https://ribbon.example.com`.
- Validate the Telegram webhook secret for every request and acknowledge callback queries.
- Money is integer rupees; dates ISO in Asia/Kolkata. Calculate prices and discounts server-side.
- Voice and text share an interpretation pipeline; show a before/after card before writes; require another tap for deletion.
- Atomic capacity, stock and order creation via TransactWriteItems. Compute capacity limit in code; never do arithmetic in a ConditionExpression.
- Telegram callback data is at most 64 bytes; never send task tokens in buttons.
- Escape customer text and render tracking links only for https URLs.
- Least privilege per Lambda; do not run destructive AWS commands or deploy to another stack.
- Run acceptance checks before committing.
