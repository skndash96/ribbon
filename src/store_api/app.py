"""Storefront API bootstrap."""

import json


def lambda_handler(event, context):
    """Serve a basic health check while the storefront is being built."""
    if event.get("requestContext", {}).get("http", {}).get("method") == "GET" and event.get("rawPath", "").endswith("/health"):
        return {"statusCode": 200, "headers": {"content-type": "application/json"}, "body": json.dumps({"status": "ok"})}
    return {"statusCode": 404, "body": json.dumps({"error": "Not found"})}
