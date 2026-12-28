"""Records token usage, requests, latency and errors for each Claude API call.

Wrap calls with tracked_create / atracked_create. Logging failures are swallowed:
tracking must never break the app.
"""
import logging
import time
from contextlib import asynccontextmanager, contextmanager

from app import db
from security import redaction

from . import cost_calculator, token_counter, usage_context
from .usage_models import CostBreakdown, TokenUsage, UsageRecord

log = logging.getLogger("usage_tracking")

_INSERT = ("INSERT api_usage (feature, model, input_tokens, output_tokens, cache_read_tokens, "
           "cache_creation_tokens, total_tokens, cost_usd, latency_ms, status, error, request_id, ticket_id, chat_session_id) "
           "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)")


def record(rec: UsageRecord) -> None:
    """Stores one call's usage with the ticket or chat it was made for (from usage_context); a failure is logged, never raised."""
    t = rec.tokens
    try:
        ticket_id, chat_session_id = usage_context.current()
        db.execute(_INSERT, (rec.feature, rec.model, t.input_tokens, t.output_tokens, t.cache_read_tokens,
                             t.cache_creation_tokens, t.total_tokens, round(rec.cost.total_usd, 6),
                             rec.latency_ms, rec.status, (rec.error or None) and redaction.scrub(rec.error, 500), rec.request_id, ticket_id, chat_session_id))
    except Exception:
        log.exception("failed to record usage")


def _finish(feature, model, response, started, error=None) -> None:
    tokens = token_counter.from_response(response) if response is not None else TokenUsage()
    cost = cost_calculator.calculate(model, tokens) if response is not None else CostBreakdown()
    record(UsageRecord(
        feature=feature, model=model, tokens=tokens, cost=cost,
        latency_ms=int((time.perf_counter() - started) * 1000),
        status="error" if error else "ok",
        error=f"{type(error).__name__}: {error}" if error else None,
        request_id=getattr(response, "id", None),
    ))


def record_batch_result(feature: str, model: str, message=None, error: str | None = None) -> None:
    """Records one finished Message Batches request at the batch (half) price; latency is unknown, so 0.
    A request that errored or expired is stored as an error row with no tokens."""
    tokens = token_counter.from_response(message) if message is not None else TokenUsage()
    cost = cost_calculator.calculate(model, tokens, batch=True) if message is not None else CostBreakdown()
    record(UsageRecord(feature=feature, model=model, tokens=tokens, cost=cost, latency_ms=0,
                       status="error" if error else "ok", error=error, request_id=getattr(message, "id", None)))


def tracked_create(client, feature: str, **kwargs):
    """client.messages.create(**kwargs), recorded. Re-raises API errors after logging them."""
    started = time.perf_counter()
    try:
        resp = client.messages.create(**kwargs)
    except Exception as e:
        _finish(feature, kwargs.get("model", "?"), None, started, error=e)
        raise
    _finish(feature, kwargs.get("model", "?"), resp, started)
    return resp


async def atracked_create(client, feature: str, **kwargs):
    started = time.perf_counter()
    try:
        resp = await client.messages.create(**kwargs)
    except Exception as e:
        _finish(feature, kwargs.get("model", "?"), None, started, error=e)
        raise
    _finish(feature, kwargs.get("model", "?"), resp, started)
    return resp


@contextmanager
def tracked_stream(client, feature: str, **kwargs):
    """Streaming counterpart of tracked_create.

        with tracked_stream(client, "draft", model=..., max_tokens=..., messages=[...]) as stream:
            for text in stream.text_stream: ...

    Usage is recorded from the final message when the block exits; a failure, including one raised
    inside the caller's own with-body, is recorded as an error and re-raised.
    """
    started = time.perf_counter()
    model = kwargs.get("model", "?")
    try:
        with client.messages.stream(**kwargs) as stream:
            yield stream
            final = stream.get_final_message()
    except BaseException as e:
        _finish(feature, model, None, started, error=e)
        raise
    _finish(feature, model, final, started)


@asynccontextmanager
async def atracked_stream(client, feature: str, **kwargs):
    started = time.perf_counter()
    model = kwargs.get("model", "?")
    try:
        async with client.messages.stream(**kwargs) as stream:
            yield stream
            final = await stream.get_final_message()
    except BaseException as e:
        _finish(feature, model, None, started, error=e)
        raise
    _finish(feature, model, final, started)
