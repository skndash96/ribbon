# Deployment

1. Configure an AWS profile with access to `ap-south-1`; set a budget alarm.
2. Run `sam validate --lint`, `sam build` and `sam deploy --guided --stack-name ribbon --region ap-south-1 --capabilities CAPABILITY_IAM`.
3. Set SSM parameters `/ribbon/telegram_token` and `/ribbon/telegram_secret` as SecureString and `/ribbon/model_id` as String. A random secret can be generated with `openssl rand -hex 16`. Do not place secret values in shell history.
4. Read `ApiUrl` from the stack outputs and set the Telegram webhook to `<ApiUrl>/tg`, specifying the same secret token with Telegram's `secret_token` field.
5. Optionally set `/ribbon/web_url` to the hosted storefront URL.

The `ApiUrl` output includes the throttled `/live` stage. Do not remove that stage from the webhook URL.
