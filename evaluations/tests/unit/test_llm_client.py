"""The central Claude client: task settings applied, usage tracked, stop reasons checked (no database, no network)."""
import asyncio
import re
from pathlib import Path

import anthropic
import httpx
import pytest

from helpers import AsyncFakeClient, AsyncRaisingClient, FakeClient, RaisingClient, message, text, tool_use
from llm import client as llm_client
from llm.errors import AIError
from usage_tracking import usage_logger

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def usage(monkeypatch):
    """Capture usage records instead of writing them to the database."""
    records = []
    monkeypatch.setattr(usage_logger, "record", records.append)
    return records


def test_create_applies_the_task_settings_and_passes_the_request_through(monkeypatch, usage):
    fake = FakeClient(message(tool_use("record_triage", {}), stop_reason="tool_use"))
    monkeypatch.setattr(llm_client, "client", fake)
    tools, msgs = [{"name": "t"}], [{"role": "user", "content": "hi"}]

    llm_client.create("triage", tools=tools, messages=msgs)

    (call,) = fake.calls
    assert call["max_tokens"] == 2000 and call["output_config"] == {"effort": "low"}
    assert call["tools"] == tools and call["messages"] == msgs and "tool_choice" not in call


def test_create_logs_usage_under_the_task_name(monkeypatch, usage):
    monkeypatch.setattr(llm_client, "client", FakeClient(message(text("ok"), stop_reason="end_turn")))
    llm_client.create("draft", system="s", messages=[])
    (rec,) = usage
    assert rec.feature == "draft" and rec.status == "ok" and rec.tokens.input_tokens == 100


@pytest.mark.parametrize("reason,fragment", [("refusal", "declined"), ("max_tokens", "cut off")])
def test_unusable_responses_raise_but_are_still_logged(monkeypatch, usage, reason, fragment):
    monkeypatch.setattr(llm_client, "client", FakeClient(message(text("x"), stop_reason=reason)))
    with pytest.raises(AIError, match=fragment):
        llm_client.create("draft", messages=[])
    assert [r.feature for r in usage] == ["draft"], "the call cost money, so it must be recorded"


def test_sdk_errors_are_logged_and_reraised_unchanged(monkeypatch, usage):
    err = anthropic.RateLimitError("slow down", response=httpx.Response(429, request=httpx.Request("POST", "http://x")),
                                   body=None)
    monkeypatch.setattr(llm_client, "client", RaisingClient(err))
    with pytest.raises(anthropic.RateLimitError):
        llm_client.create("triage", messages=[])
    (rec,) = usage
    assert rec.status == "error" and "RateLimitError" in rec.error


def test_unknown_task_fails_before_any_request(monkeypatch, usage):
    fake = FakeClient()
    monkeypatch.setattr(llm_client, "client", fake)
    with pytest.raises(ValueError, match="Unknown Claude task"):
        llm_client.create("chat", messages=[])
    assert fake.calls == [] and usage == []


def test_a_caller_cannot_override_the_task_settings(monkeypatch, usage):
    monkeypatch.setattr(llm_client, "client", FakeClient(message(text("x"), stop_reason="end_turn")))
    with pytest.raises(TypeError):
        llm_client.create("draft", max_tokens=1, messages=[])


def test_async_create_applies_settings_logs_and_checks(monkeypatch, usage):
    fake = AsyncFakeClient(message(text("done"), stop_reason="end_turn"))
    monkeypatch.setattr(llm_client, "aclient", fake)
    resp = asyncio.run(llm_client.acreate("analytics", system="s", tools=[], messages=[]))
    assert resp.content[0].text == "done" and fake.calls[0]["max_tokens"] == 4000
    assert [r.feature for r in usage] == ["analytics"]


def test_async_refusal_and_errors(monkeypatch, usage):
    monkeypatch.setattr(llm_client, "aclient", AsyncFakeClient(message(text("no"), stop_reason="refusal")))
    with pytest.raises(AIError, match="declined"):
        asyncio.run(llm_client.acreate("analytics", messages=[]))
    monkeypatch.setattr(llm_client, "aclient", AsyncRaisingClient(RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        asyncio.run(llm_client.acreate("analytics", messages=[]))
    assert [r.status for r in usage] == ["ok", "error"]


def test_clients_use_the_configured_timeout_and_retries():
    from app.config import CLAUDE_MAX_RETRIES, CLAUDE_TIMEOUT_S

    for c in (llm_client.client, llm_client.aclient):
        assert c.max_retries == CLAUDE_MAX_RETRIES and c.timeout == CLAUDE_TIMEOUT_S


def test_only_llm_client_builds_sdk_clients_and_nothing_else_sets_model_settings():
    ctor = re.compile(r"anthropic\.(Async)?Anthropic\s*\(")
    settings = re.compile(r"\b(max_tokens|output_config)\s*=")
    builders, setters = [], []
    for f in (ROOT / "backend").rglob("*.py"):
        if ".venv" in f.parts or "__pycache__" in f.parts:
            continue
        rel = f.relative_to(ROOT).as_posix()
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            code = line.split("#", 1)[0]
            if ctor.search(code) and rel != "backend/llm/client.py":
                builders.append(f"{rel}:{n}")
            if settings.search(code) and not rel.startswith(("backend/llm/", "backend/usage_tracking/")):
                setters.append(f"{rel}:{n}")
    assert not builders, f"build clients only in llm/client.py: {builders}"
    assert not setters, f"set model, max_tokens and effort only in llm/models.py: {setters}"
