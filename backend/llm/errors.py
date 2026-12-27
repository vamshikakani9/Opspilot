"""Turn Claude API failures into clear, typed errors the API can return.

Two sources of trouble are handled:
- exceptions raised by the SDK (auth, rate limits, overload, timeouts, connection problems)
- "successful" responses that are unusable: refusals and output cut off by max_tokens

Classification only: there is deliberately no retry or fallback here. The SDK already retries 429/5xx/timeouts
with backoff (CLAUDE_MAX_RETRIES), and refusal fallbacks are not enabled. An error that reaches this module
is final, so it is mapped to a message and HTTP status the user can act on.
"""
import anthropic


class AIError(RuntimeError):
    """A Claude problem with a user-safe message and the HTTP status to return."""

    def __init__(self, detail: str, status_code: int = 502):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def translate(exc: BaseException) -> AIError:
    if isinstance(exc, AIError):
        return exc
    if isinstance(exc, TypeError) and "authentication method" in str(exc):
        return AIError("Claude is not configured: set ANTHROPIC_API_KEY in .env (or sign in with `ant auth login`), "
                       "then restart the backend.", 503)
    if isinstance(exc, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
        return AIError("Claude rejected the credentials. Check ANTHROPIC_API_KEY in .env.", 503)
    if isinstance(exc, anthropic.PaymentRequiredError):
        return AIError("Claude API billing problem: check the plan or credit balance on the Anthropic account.", 402)
    if isinstance(exc, anthropic.RateLimitError):
        return AIError("Claude is rate limiting requests. Wait a moment and try again.", 429)
    if isinstance(exc, (anthropic.APITimeoutError, anthropic.GatewayTimeoutError, anthropic.DeadlineExceededError)):
        return AIError("Claude took too long to respond. Try again.", 504)
    if isinstance(exc, (anthropic.OverloadedError, anthropic.ServiceUnavailableError, anthropic.InternalServerError)):
        return AIError("Claude is temporarily unavailable. Try again shortly.", 503)
    if isinstance(exc, anthropic.APIConnectionError):
        return AIError("Cannot reach the Claude API. Check the internet connection.", 502)
    if isinstance(exc, anthropic.BadRequestError):
        return AIError(f"Claude rejected the request: {getattr(exc, 'message', exc)}", 502)
    if isinstance(exc, anthropic.APIStatusError):
        return AIError(f"Claude API error ({exc.status_code}).", 502)
    return AIError(f"Unexpected AI error: {type(exc).__name__}", 500)


def check_response(resp) -> None:
    """Raise AIError if the model refused or its output was cut off."""
    reason = getattr(resp, "stop_reason", None)
    if reason == "refusal":
        details = getattr(resp, "stop_details", None)
        category = getattr(details, "category", None)
        raise AIError("Claude declined to process this request" + (f" ({category})." if category else "."), 422)
    if reason == "max_tokens":
        raise AIError("Claude's answer was cut off before it finished. Try again.", 502)
