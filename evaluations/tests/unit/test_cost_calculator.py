import pytest

from usage_tracking.cost_calculator import PRICING, calculate
from usage_tracking.usage_models import TokenUsage


def test_sonnet_55_list_price():
    c = calculate("claude-sonnet-5-5", TokenUsage(input_tokens=1_000_000, output_tokens=1_000_000))
    assert c.total_usd == pytest.approx(12.0)


def test_cache_read_is_cheaper_than_input():
    read = calculate("claude-sonnet-5-5", TokenUsage(cache_read_tokens=1_000_000)).total_usd
    fresh = calculate("claude-sonnet-5-5", TokenUsage(input_tokens=1_000_000)).total_usd
    assert read < fresh


def test_cache_write_costs_more_than_input():
    write = calculate("claude-sonnet-5-5", TokenUsage(cache_creation_tokens=1_000_000)).total_usd
    assert write == pytest.approx(2.0 * 1.25)


def test_haiku_55_long_prompt_tier():
    short = calculate("claude-haiku-5-5", TokenUsage(input_tokens=100_000)).input_usd
    long_ = calculate("claude-haiku-5-5", TokenUsage(input_tokens=200_000)).input_usd
    assert long_ / 200_000 > short / 100_000


def test_unknown_model_fails_closed_at_the_highest_known_price_and_is_flagged():
    """An unpriced model is counted at the highest price per column, never as free, and marked pricing_known=False."""
    from usage_tracking.cost_calculator import highest_rates
    inp, out, cache = highest_rates()
    c = calculate("claude-made-up", TokenUsage(input_tokens=1_000_000, output_tokens=1_000_000, cache_read_tokens=1_000_000))
    assert c.pricing_known is False
    assert (c.input_usd, c.output_usd, c.cache_read_usd) == (inp, out, cache)
    assert inp == max(r[0] for r in PRICING.values()) and out == max(r[1] for r in PRICING.values())
    assert calculate("claude-made-up", TokenUsage(input_tokens=1000), batch=True).input_usd == 1000 * inp / 2_000_000


def test_default_model_has_pricing():
    from app.config import MODEL
    assert MODEL in PRICING


def test_batch_calls_cost_half():
    usage = TokenUsage(input_tokens=1_000_000, output_tokens=1_000_000, cache_read_tokens=1_000_000)
    full = calculate("claude-sonnet-5-5", usage).total_usd
    assert calculate("claude-sonnet-5-5", usage, batch=True).total_usd == pytest.approx(full / 2)
