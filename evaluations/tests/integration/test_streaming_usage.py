"""The streaming wrapper must log usage like the non-streaming one."""
import asyncio

import pytest

from app import db
from helpers import FakeAsyncStreamClient, FakeStreamClient, message, text
from usage_tracking import atracked_stream, tracked_stream


def _last():
    return db.query("SELECT TOP 1 * FROM api_usage ORDER BY id DESC")[0]


def test_streaming_call_is_recorded_with_tokens_and_cost():
    client = FakeStreamClient(message(text("hi"), stop_reason="end_turn"))
    with tracked_stream(client, "draft", model="claude-sonnet-5-5", max_tokens=10, messages=[]) as stream:
        assert stream is not None
    row = _last()
    assert row["feature"] == "draft" and row["status"] == "ok"
    assert (row["input_tokens"], row["output_tokens"]) == (100, 50) and float(row["cost_usd"]) > 0


def test_error_inside_the_with_body_is_logged_and_reraised():
    client = FakeStreamClient(message(text("hi")))
    with pytest.raises(ValueError):
        with tracked_stream(client, "draft", model="claude-sonnet-5-5") as _:
            raise ValueError("consumer blew up")
    row = _last()
    assert row["status"] == "error" and "consumer blew up" in row["error"]


def test_async_streaming_call_is_recorded():
    async def go():
        client = FakeAsyncStreamClient(message(text("hi"), stop_reason="end_turn"))
        async with atracked_stream(client, "analytics", model="claude-sonnet-5-5") as stream:
            assert stream is not None

    asyncio.run(go())
    row = _last()
    assert row["feature"] == "analytics" and row["status"] == "ok" and row["total_tokens"] == 150
