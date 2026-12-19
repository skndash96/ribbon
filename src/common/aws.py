"""Shared AWS configuration and service clients."""

import logging
import os
from functools import lru_cache

import boto3
from botocore.exceptions import ClientError

LOG = logging.getLogger(__name__)


@lru_cache(maxsize=32)
def get_param(name):
    """Read a configuration parameter once per warm Lambda container."""
    return boto3.client("ssm").get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"]


def get_param_or_default(name, default):
    """Use the fallback only when the requested SSM parameter is missing."""
    try:
        return get_param(name)
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ParameterNotFound":
            raise
        LOG.warning("Optional SSM parameter %s is missing; using fallback", name)
        return default


def table():
    """Return the application's DynamoDB table."""
    return boto3.resource("dynamodb").Table(os.environ["TABLE"])


def bucket_name():
    """Return the private media bucket name."""
    return os.environ["BUCKET"]
