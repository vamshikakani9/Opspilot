"""Extract input / output / total token counts from API responses."""
from .usage_models import TokenUsage


def from_response(response) -> TokenUsage:
    """Build a TokenUsage from an Anthropic Message's `usage` block.

    The API reports cache reads/writes separately from `input_tokens`, so each
    bucket is counted once; `total_tokens` is the sum of all four.
    """
    u = getattr(response, "usage", None)
    if u is None:
        return TokenUsage()
    return TokenUsage(
        input_tokens=getattr(u, "input_tokens", 0) or 0,
        output_tokens=getattr(u, "output_tokens", 0) or 0,
        cache_read_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
        cache_creation_tokens=getattr(u, "cache_creation_input_tokens", 0) or 0,
    )


class TokenCounter:
    """Accumulates usage across the several API calls of one agent run."""

    def __init__(self):
        self.usage = TokenUsage()
        self.calls = 0

    def add(self, response) -> TokenUsage:
        self.usage = self.usage + from_response(response)
        self.calls += 1
        return self.usage
