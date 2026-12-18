"""Agent loop + hooks + database + usage tracking, with a scripted fake Claude (costs nothing)."""
import json

import pytest

from app import agent, db
from helpers import FakeClient, message, tool_use
from llm import client as llm_client


def _reply_rows(tid):
    return db.query("SELECT * FROM replies WHERE ticket_id=?", (tid,))


def _tool_results(call):
    """tool_result blocks the agent sent back to Claude in a request."""
    last = call["messages"][-1]["content"]
    return last if isinstance(last, list) else []


def test_draft_is_saved_pending_and_grounded_in_docs(make_ticket, monkeypatch):
    tid = make_ticket("Refund?", "I bought 12 days ago, can I get a refund?")
    fake = FakeClient(
        message(tool_use("search_docs", {"query": "refund policy"})),
        message(tool_use("draft_reply", {"draft": "Refunds are available within 30 days.", "source_doc_ids": [1]}, "tu_2")),
    )
    monkeypatch.setattr(llm_client, "client", fake)

    rid = agent.draft(tid)

    reply = _reply_rows(tid)[0]
    assert reply["id"] == rid and reply["status"] == "pending"
    assert db.query("SELECT status FROM tickets WHERE id=?", (tid,))[0]["status"] == "drafted"
    docs = _tool_results(fake.calls[1])[0]["content"]
    assert "Refund Policy" in docs            # search_docs result was fed back to Claude


def test_agent_can_never_send_a_reply(make_ticket, monkeypatch):
    tid = make_ticket()
    fake = FakeClient(
        message(tool_use("send_reply", {"text": "Refund sent!"})),
        message(tool_use("draft_reply", {"draft": "Needs review."}, "tu_2")),
    )
    monkeypatch.setattr(llm_client, "client", fake)

    agent.draft(tid)

    blocked = _tool_results(fake.calls[1])[0]
    assert blocked["is_error"] is True and "Blocked by hook" in blocked["content"]
    assert [r["status"] for r in _reply_rows(tid)] == ["pending"]
    assert db.query("SELECT status FROM tickets WHERE id=?", (tid,))[0]["status"] != "resolved"


def test_empty_draft_is_rejected_then_agent_retries(make_ticket, monkeypatch):
    tid = make_ticket()
    fake = FakeClient(
        message(tool_use("draft_reply", {"draft": "   "})),
        message(tool_use("draft_reply", {"draft": "A real draft."}, "tu_2")),
    )
    monkeypatch.setattr(llm_client, "client", fake)
    agent.draft(tid)
    assert _tool_results(fake.calls[1])[0]["is_error"] is True
    assert [r["draft"] for r in _reply_rows(tid)] == ["A real draft."]


def test_agent_gives_up_after_max_turns(make_ticket, monkeypatch):
    tid = make_ticket()
    fake = FakeClient(*[message(tool_use("search_docs", {"query": "anything"}, f"tu_{i}")) for i in range(6)])
    monkeypatch.setattr(llm_client, "client", fake)
    with pytest.raises(RuntimeError):
        agent.draft(tid)
    assert _reply_rows(tid) == []


def test_triage_stores_classification_and_prompt_version(make_ticket, monkeypatch):
    tid = make_ticket("Charged twice", "I was charged twice this month")
    fake = FakeClient(message(tool_use("record_triage", {"category": "billing", "priority": "high", "sentiment": "negative"})))
    monkeypatch.setattr(llm_client, "client", fake)

    agent.triage(tid)

    t = db.query("SELECT category, priority, sentiment, status FROM tickets WHERE id=?", (tid,))[0]
    assert (t["category"], t["priority"], t["sentiment"], t["status"]) == ("billing", "high", "negative", "triaged")
    audit = db.query("SELECT detail FROM audit_log WHERE action='triage' ORDER BY id DESC")[0]["detail"]
    assert json.loads(audit)["prompt_version"]
    assert "tool_choice" not in fake.calls[0]   # forced tool_choice is a 400 on Sonnet 5.5 / Opus 5.5


def test_every_claude_call_is_usage_tracked(make_ticket, monkeypatch):
    tid = make_ticket()
    monkeypatch.setattr(llm_client, "client", FakeClient(
        message(tool_use("record_triage", {"category": "other", "priority": "low", "sentiment": "neutral"}))))
    agent.triage(tid)
    row = db.query("SELECT TOP 1 * FROM api_usage WHERE request_id LIKE 'msg_fake%' ORDER BY id DESC")[0]
    assert row["feature"] == "triage" and row["status"] == "ok"
    assert row["input_tokens"] == 100 and row["output_tokens"] == 50 and float(row["cost_usd"]) > 0


def test_failed_claude_call_is_logged_as_error(make_ticket, monkeypatch):
    class Boom:
        messages = None

        def __init__(self):
            self.messages = self

        def create(self, **kw):
            raise ConnectionError("network down")

    tid = make_ticket()
    monkeypatch.setattr(llm_client, "client", Boom())
    with pytest.raises(ConnectionError):
        agent.triage(tid)
    row = db.query("SELECT TOP 1 * FROM api_usage ORDER BY id DESC")[0]
    assert row["status"] == "error" and "network down" in row["error"]


def test_tool_calls_are_audited_by_post_hook(make_ticket, monkeypatch):
    tid = make_ticket()
    monkeypatch.setattr(llm_client, "client", FakeClient(
        message(tool_use("search_docs", {"query": "shipping times"})),
        message(tool_use("draft_reply", {"draft": "ok"}, "tu_2"))))
    agent.draft(tid)
    actions = {r["action"] for r in db.query("SELECT action FROM audit_log WHERE actor='agent'")}
    assert "tool:search_docs" in actions
