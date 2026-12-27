"""API cost from token usage and model pricing.

Prices are USD per million tokens (Anthropic first-party API list prices as of
2026-11). Update PRICING when prices change. A model with no entry fails closed: it is costed at the highest
known price in every column (so a spending cap can never be dodged by an unpriced model) and flagged with
pricing_known=False.
"""
from .usage_models import CostBreakdown, TokenUsage

# model: (input, output, cache_read). Cache writes (5-minute) are billed at 1.25x input.
PRICING = {
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-sonnet-5": (2.00, 10.00, 0.20),
    "claude-opus-5-5": (4.00, 20.00, 0.20),
    "claude-opus-5": (5.00, 25.00, 0.50),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "claude-haiku-4-5": (1.00, 5.00, 0.10),
}
CACHE_WRITE_MULTIPLIER = 1.25
BATCH_MULTIPLIER = 0.5  # Message Batches API: half price on every token
# Haiku 5.5 prices above apply to prompts up to 100K tokens; longer prompts cost more.
HAIKU_55_LONG = (0.50, 2.50, 0.05)
HAIKU_55_THRESHOLD = 100_000


def highest_rates() -> tuple:
    """Returns the highest known input, output and cache-read price: what an unpriced model is counted at."""
    return tuple(max(col) for col in zip(*PRICING.values(), HAIKU_55_LONG, strict=True))


def _rates(model: str, usage: TokenUsage):
    if model == "claude-haiku-5-5":
        prompt = usage.input_tokens + usage.cache_read_tokens + usage.cache_creation_tokens
        if prompt > HAIKU_55_THRESHOLD:
            return HAIKU_55_LONG
    return PRICING.get(model)


def calculate(model: str, usage: TokenUsage, batch: bool = False) -> CostBreakdown:
    """Prices a call from its token usage; batch=True applies the Message Batches discount.
    An unpriced model is counted at the highest known price and marked pricing_known=False."""
    rates = _rates(model, usage)
    known = rates is not None
    inp, out, cache_read = rates or highest_rates()
    m = 1_000_000 / (BATCH_MULTIPLIER if batch else 1)
    return CostBreakdown(
        input_usd=usage.input_tokens * inp / m,
        output_usd=usage.output_tokens * out / m,
        cache_read_usd=usage.cache_read_tokens * cache_read / m,
        cache_creation_usd=usage.cache_creation_tokens * inp * CACHE_WRITE_MULTIPLIER / m,
        pricing_known=known,
    )
