.PHONY: build deploy sync logs test
build:
	sam build
deploy:
	sam deploy --stack-name ribbon --region ap-south-1 --capabilities CAPABILITY_IAM
sync:
	sam sync --stack-name ribbon --region ap-south-1 --watch
logs:
	sam logs --stack-name ribbon --region ap-south-1 --name TgWebhookFunction --tail
test:
	python3.12 -m pytest -q
