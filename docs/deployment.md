# Deployment

1. Configure an AWS profile with access to `ap-south-1`; set a budget alarm.
2. Run `sam validate --lint`, `sam build` and `sam deploy --guided --stack-name ribbon --region ap-south-1 --capabilities CAPABILITY_IAM`.
3. Set SSM parameters `/ribbon/telegram_token` and `/ribbon/telegram_secret` as SecureString and `/ribbon/model_id` as String. A random secret can be generated with `openssl rand -hex 16`. Do not place secret values in shell history.
4. Read `ApiUrl` from the stack outputs and set the Telegram webhook to `<ApiUrl>/tg`, specifying the same secret token with Telegram's `secret_token` field. The webhook uses the Telegram secret header and runs work asynchronously. For example, after setting `TG_TOKEN` privately in your shell:

   ```sh
   API_URL=$(aws cloudformation describe-stacks --stack-name ribbon --region ap-south-1 --query 'Stacks[0].Outputs[?OutputKey==`ApiUrl`].OutputValue' --output text)
   TG_SECRET=$(aws ssm get-parameter --name /ribbon/telegram_secret --with-decryption --region ap-south-1 --query Parameter.Value --output text)
   curl -fsS "https://api.telegram.org/bot${TG_TOKEN}/setWebhook" --data-urlencode "url=${API_URL}/tg" --data-urlencode "secret_token=${TG_SECRET}"
   ```

   Do not paste expanded commands or output into a ticket or commit; they may expose the bot token.
5. Run `.venv/bin/python scripts/publish_web.py` to upload the static site to the stack's Amplify `main` branch. It injects the deployed API base URL into the archive. After the job succeeds, set `/ribbon/web_url` (String) to the `WebUrl` stack output. Redeploy the site with the script after frontend changes; the branch uses manual ZIP deployments.

The `ApiUrl` output includes the throttled `/live` stage. Do not remove that stage from the webhook URL.

## Service checks and account readiness

Run `AWS_DEFAULT_REGION=ap-south-1 .venv/bin/python scripts/check_services.py` after
setting `/ribbon/model_id`. The local development dependencies include
`botocore[crt]` for AWS CLI login-based credentials. An AWS account still
under verification may list Bedrock models but deny Converse calls; account
verification must complete before catalog extraction can work.

For Phase 5, choose a Converse model supporting images and tool use. Run
`python scripts/tamper_test.py --synthetic` with AWS credentials and DejaVu Sans
installed. This creates a test store with no Telegram recipient, uploads three
clearly labelled test images, and exercises the deployed approval, dispatch,
duplicate-reference and rejection flows. It uses billable AWS services.
Use `python scripts/browser_smoke.py <WebUrl>` for the demo. Verify Telegram photo
cards, CSV downloads and UPI app handoff separately on a phone.

The Telegram token should be entered locally, not sent in chat or committed:

```sh
read -rsp 'Telegram bot token: ' TG_TOKEN; echo
aws ssm put-parameter --region ap-south-1 --name /ribbon/telegram_token \
  --type SecureString --value "$TG_TOKEN" --overwrite
unset TG_TOKEN
```
