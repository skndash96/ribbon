"""Foundation smoke tests without AWS calls."""

from unittest.mock import patch

from botocore.exceptions import ClientError

from common.aws import get_param_or_default
from store_api.app import lambda_handler


def test_health():
    """The health route must be usable before later APIs exist."""
    response = lambda_handler({"rawPath": "/live/health", "requestContext": {"http": {"method": "GET"}}}, None)
    assert response["statusCode"] == 200
    assert '"ok"' in response["body"]


def test_optional_ssm_parameter_fallback():
    """A missing optional URL must not break onboarding."""
    error = ClientError({"Error": {"Code": "ParameterNotFound", "Message": "missing"}}, "GetParameter")
    with patch("common.aws.get_param", side_effect=error):
        assert get_param_or_default("/ribbon/web_url", "https://ribbon.example.com") == "https://ribbon.example.com"


def test_ssm_access_denied_is_not_hidden():
    """Only a genuinely missing parameter gets a fallback."""
    error = ClientError({"Error": {"Code": "AccessDeniedException", "Message": "denied"}}, "GetParameter")
    with patch("common.aws.get_param", side_effect=error):
        try:
            get_param_or_default("/ribbon/web_url", "fallback")
        except ClientError:
            pass
        else:
            raise AssertionError("IAM error was hidden")
