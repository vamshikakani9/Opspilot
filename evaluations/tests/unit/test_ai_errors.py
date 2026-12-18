from types import SimpleNamespace as NS

import anthropic
import httpx
import pytest

from app.ai_errors import AIError, check_response, translate

REQ = httpx.Request("POST", "https://api.anthropic.com/v1/messages")


def status_error(cls, code):
    return cls("boom", response=httpx.Response(code, request=REQ), body=None)


@pytest.mark.parametrize("exc,status,text", [
    (status_error(anthropic.AuthenticationError, 401), 503, "credentials"),
    (status_error(anthropic.PermissionDeniedError, 403), 503, "credentials"),
    (status_error(anthropic.PaymentRequiredError, 402), 402, "billing"),
    (status_error(anthropic.RateLimitError, 429), 429, "rate limiting"),
    (status_error(anthropic.OverloadedError, 529), 503, "temporarily unavailable"),
    (status_error(anthropic.InternalServerError, 500), 503, "temporarily unavailable"),
    (status_error(anthropic.ServiceUnavailableError, 503), 503, "temporarily unavailable"),
    (anthropic.APITimeoutError(request=REQ), 504, "too long"),
    (anthropic.APIConnectionError(request=REQ), 502, "Cannot reach"),
    (status_error(anthropic.BadRequestError, 400), 502, "rejected the request"),
    (status_error(anthropic.NotFoundError, 404), 502, "404"),
    (TypeError("Could not resolve authentication method. Expected one of api_key"), 503, "not configured"),
])
def test_sdk_errors_become_clear_messages(exc, status, text):
    err = translate(exc)
    assert err.status_code == status and text in err.detail


def test_unknown_exceptions_are_500_without_leaking_details():
    err = translate(KeyError("secret-internal-thing"))
    assert err.status_code == 500 and "secret" not in err.detail


def test_ai_error_passes_through_unchanged():
    e = AIError("x", 422)
    assert translate(e) is e


def test_ai_error_is_a_runtime_error():
    assert issubclass(AIError, RuntimeError)


def test_refusal_is_reported_with_category():
    with pytest.raises(AIError) as ei:
        check_response(NS(stop_reason="refusal", stop_details=NS(category="cyber")))
    assert ei.value.status_code == 422 and "cyber" in ei.value.detail


def test_refusal_without_details():
    with pytest.raises(AIError):
        check_response(NS(stop_reason="refusal"))


def test_truncated_output_is_an_error():
    with pytest.raises(AIError) as ei:
        check_response(NS(stop_reason="max_tokens"))
    assert "cut off" in ei.value.detail


@pytest.mark.parametrize("reason", ["end_turn", "tool_use", "stop_sequence", None])
def test_normal_stop_reasons_pass(reason):
    check_response(NS(stop_reason=reason))
