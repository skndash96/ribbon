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
text or voice shop names (asynchronous Transcribe), media storage, and `/avatar` and
`/welcome`. Catalog extraction, publishing, the storefront and payment flow are
**not implemented yet**; product text and voice are only acknowledged.

To deploy (requires credentials and explicit approval):

```sh
sam deploy --guided --stack-name ribbon --region ap-south-1 --capabilities CAPABILITY_IAM
```

Never commit Telegram credentials. Configure SSM parameters `/ribbon/telegram_token` and `/ribbon/telegram_secret` as SecureString, `/ribbon/model_id` as String, and optionally `/ribbon/web_url`. See `docs/deployment.md`.
