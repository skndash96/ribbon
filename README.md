# Ribbon

A voice-first order desk for home sellers. A maker talks to a Telegram bot to build a storefront; customers place orders subject to capacity and stock constraints. Payment screenshots are only pre-checked: the maker must confirm actual receipt in their bank app.

## Phase 1–2 development

Requires Python 3.12, AWS SAM and an AWS account in `ap-south-1`.

```sh
python3.12 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
sam validate --lint
sam build
```

Phase 2 supports secure Telegram webhook registration, language/shop name/UPI setup,
Bedrock-assisted product and name brainstorming by text or voice (asynchronous Transcribe),
media storage, and `/avatar` and
`/welcome`. Catalog extraction, publishing, the storefront and payment flow are
**not implemented yet**; product text and voice are only acknowledged.

During signup, tap **Help me find an idea**, describe your interests, or give a
shop name. Tap a suggested name to continue to UPI, or use `/name My Shop`
to skip brainstorming. Ribbon keeps the last five exchanges in temporary setup
state, removed on signup. The UPI step is handled outside Bedrock.

To deploy (requires credentials and explicit approval):

```sh
sam deploy --guided --stack-name ribbon --region ap-south-1 --capabilities CAPABILITY_IAM
```

Never commit Telegram credentials. Configure SSM parameters `/ribbon/telegram_token` and `/ribbon/telegram_secret` as SecureString, `/ribbon/model_id` as String, and optionally `/ribbon/web_url`. See `docs/deployment.md`.
