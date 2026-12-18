"""The analytics chat end to end: scripted Claude -> hooks -> real MCP server subprocess -> real database."""
import asyncio

import pytest

from app import analytics, db
from helpers import AsyncFakeClient, message, text, tool_use
from llm import client as llm_client
from llm import errors as ai_errors


def ask(question="how many tickets?"):
    return asyncio.run(analytics.ask(question))


def _tool_result(client, call_index=1):
    return client.calls[call_index]["messages"][-1]["content"][0]


def test_claude_calls_an_mcp_tool_and_answers(monkeypatch):
    fake = AsyncFakeClient(
        message(tool_use("ticket_summary", {})),
        message(text("You have tickets in several statuses."), stop_reason="end_turn"),
    )
    monkeypatch.setattr(llm_client, "aclient", fake)
    assert ask() == "You have tickets in several statuses."
    result = _tool_result(fake)
    assert result["is_error"] is False and "status:" in result["content"]
    assert {t["name"] for t in fake.calls[0]["tools"]} == {"get_schema", "run_select", "ticket_summary"}


def test_select_runs_for_real_against_the_database(monkeypatch):
    fake = AsyncFakeClient(
        message(tool_use("run_select", {"sql": "SELECT COUNT(*) AS n FROM tickets"})),
        message(text("done"), stop_reason="end_turn"),
    )
    monkeypatch.setattr(llm_client, "aclient", fake)
    ask()
    expected = db.query("SELECT COUNT(*) AS n FROM tickets")[0]["n"]
    # query results reach Claude wrapped as data, with the tool name on the tag
    assert _tool_result(fake)["content"].splitlines() == ['<query_result tool="run_select">', "n", str(expected), "</query_result>"]


def test_write_attempts_are_blocked_by_the_hook_before_reaching_the_server(monkeypatch):
    fake = AsyncFakeClient(
        message(tool_use("run_select", {"sql": "DELETE FROM tickets"})),
        message(text("I cannot do that."), stop_reason="end_turn"),
    )
    monkeypatch.setattr(llm_client, "aclient", fake)
    ask()
    blocked = _tool_result(fake)
    assert blocked["is_error"] is True and "Blocked by hook" in blocked["content"]


def test_server_side_rejections_come_back_as_tool_errors(monkeypatch):
    fake = AsyncFakeClient(
        message(tool_use("run_select", {"sql": "SELECT * FROM audit_log"})),
        message(text("not allowed"), stop_reason="end_turn"),
    )
    monkeypatch.setattr(llm_client, "aclient", fake)
    ask()
    err = _tool_result(fake)
    assert err["is_error"] is True and "audit_log" in err["content"]


def test_tool_calls_are_audited_and_usage_is_tracked(monkeypatch):
    monkeypatch.setattr(llm_client, "aclient", AsyncFakeClient(
        message(tool_use("ticket_summary", {})), message(text("ok"), stop_reason="end_turn")))
    ask()
    assert "tool:ticket_summary" in {r["action"] for r in db.query("SELECT action FROM audit_log")}
    feats = [r["feature"] for r in db.query("SELECT feature FROM api_usage WHERE request_id LIKE 'msg_fake%'")]
    assert feats == ["analytics", "analytics"]


def test_gives_up_after_too_many_steps(monkeypatch):
    monkeypatch.setattr(llm_client, "aclient", AsyncFakeClient(
        *[message(tool_use("ticket_summary", {}, f"tu_{i}")) for i in range(3)]))
    with pytest.raises(ai_errors.AIError, match="too many steps"):
        asyncio.run(analytics.ask("loop forever", max_turns=3))


def test_refusal_stops_the_chat(monkeypatch):
    monkeypatch.setattr(llm_client, "aclient", AsyncFakeClient(message(text("no"), stop_reason="refusal")))
    with pytest.raises(ai_errors.AIError, match="declined"):
        ask()
