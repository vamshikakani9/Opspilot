"""Claude and database failures must reach the user as clear errors and leave data consistent."""
import anthropic
import httpx
import pyodbc
import pytest

from app import agent, db
from helpers import AsyncRaisingClient, FakeClient, RaisingClient, message, text, tool_use
from llm import client as llm_client

REQ = httpx.Request("POST", "https://api.anthropic.com/v1/messages")


def sdk_error(cls, code):
    return cls("boom", response=httpx.Response(code, request=REQ), body=None)


GOOD_TRIAGE = {"category": "billing", "priority": "low", "sentiment": "neutral"}


def _status(tid):
    return db.query("SELECT status, category FROM tickets WHERE id=?", (tid,))[0]


@pytest.mark.parametrize("endpoint", ["triage", "draft"])
@pytest.mark.parametrize("exc,status,fragment", [
    (sdk_error(anthropic.RateLimitError, 429), 429, "rate limiting"),
    (sdk_error(anthropic.AuthenticationError, 401), 503, "credentials"),
    (anthropic.APITimeoutError(request=REQ), 504, "too long"),
    (sdk_error(anthropic.OverloadedError, 529), 503, "temporarily unavailable"),
    (TypeError("Could not resolve authentication method. Expected one of api_key"), 503, "not configured"),
])
def test_claude_failures_return_clear_errors(api, make_ticket, monkeypatch, endpoint, exc, status, fragment):
    tid = make_ticket()
    monkeypatch.setattr(llm_client, "client", RaisingClient(exc))
    r = api.post(f"/api/tickets/{tid}/{endpoint}")
    assert r.status_code == status and fragment in r.json()["detail"]
    assert _status(tid)["status"] == "new"            # nothing half-applied


def test_failed_calls_are_logged_as_usage_errors(api, make_ticket, monkeypatch):
    tid = make_ticket()
    monkeypatch.setattr(llm_client, "client", RaisingClient(sdk_error(anthropic.RateLimitError, 429)))
    api.post(f"/api/tickets/{tid}/triage")
    row = db.query("SELECT TOP 1 * FROM api_usage ORDER BY id DESC")[0]
    assert row["status"] == "error" and row["feature"] == "triage"


def test_refusal_is_a_422_and_changes_nothing(api, make_ticket, monkeypatch):
    tid = make_ticket()
    monkeypatch.setattr(llm_client, "client", FakeClient(message(text("no"), stop_reason="refusal")))
    r = api.post(f"/api/tickets/{tid}/triage")
    assert r.status_code == 422 and "declined" in r.json()["detail"]
    assert _status(tid)["status"] == "new"


def test_truncated_draft_saves_nothing(api, make_ticket, monkeypatch):
    tid = make_ticket()
    monkeypatch.setattr(llm_client, "client", FakeClient(message(tool_use("draft_reply", {"draft": "half a thou"}),
                                                            stop_reason="max_tokens")))
    r = api.post(f"/api/tickets/{tid}/draft")
    assert r.status_code == 502 and "cut off" in r.json()["detail"]
    assert db.query("SELECT COUNT(*) AS n FROM replies WHERE ticket_id=?", (tid,))[0]["n"] == 0


def test_triage_without_the_tool_call_is_a_502(api, make_ticket, monkeypatch):
    tid = make_ticket()
    monkeypatch.setattr(llm_client, "client", FakeClient(*[message(text("It looks like billing."), stop_reason="end_turn")] * 2))   # first try and the retry
    r = api.post(f"/api/tickets/{tid}/triage")
    assert r.status_code == 502 and "valid classification" in r.json()["detail"]
    assert _status(tid)["category"] is None


@pytest.mark.parametrize("bad", [
    {"category": "spam", "priority": "low", "sentiment": "neutral"},
    {"category": "billing", "priority": "low"},
    {"category": "billing", "priority": "critical", "sentiment": "neutral"},
])
def test_triage_with_invalid_labels_is_rejected(api, make_ticket, monkeypatch, bad):
    tid = make_ticket()
    monkeypatch.setattr(llm_client, "client", FakeClient(*[message(tool_use("record_triage", bad))] * 2))   # first try and the retry
    assert api.post(f"/api/tickets/{tid}/triage").status_code == 502
    assert _status(tid)["category"] is None


def test_draft_answering_in_plain_text_is_a_502(api, make_ticket, monkeypatch):
    tid = make_ticket()
    monkeypatch.setattr(llm_client, "client", FakeClient(message(text("Sure, here's a reply..."), stop_reason="end_turn")))
    r = api.post(f"/api/tickets/{tid}/draft")
    assert r.status_code == 502 and "did not produce a draft" in r.json()["detail"]


def test_good_triage_still_works_through_the_api(api, make_ticket, monkeypatch):
    tid = make_ticket()
    monkeypatch.setattr(llm_client, "client", FakeClient(message(tool_use("record_triage", GOOD_TRIAGE))))
    r = api.post(f"/api/tickets/{tid}/triage")
    assert r.status_code == 200 and r.json() == {**GOOD_TRIAGE, "summary": None}   # no summary sent, none stored


def test_triage_request_does_not_force_tool_choice(make_ticket, monkeypatch):
    """Forced tool_choice is a 400 on Sonnet 5.5 / Opus 5.5; the request must use strict tools instead."""
    tid = make_ticket()
    fake = FakeClient(message(tool_use("record_triage", GOOD_TRIAGE)))
    monkeypatch.setattr(llm_client, "client", fake)
    agent.triage(tid)
    sent = fake.calls[0]
    assert "tool_choice" not in sent
    assert sent["tools"][0]["strict"] is True and sent["tools"][0]["input_schema"]["additionalProperties"] is False
    assert sent["max_tokens"] >= 1000                   # room for adaptive thinking
    assert "record_triage" in sent["messages"][0]["content"]


@pytest.mark.parametrize("endpoint", ["triage", "draft"])
def test_unknown_ticket_is_404_before_any_claude_call(api, monkeypatch, endpoint):
    fake = FakeClient()
    monkeypatch.setattr(llm_client, "client", fake)
    assert api.post(f"/api/tickets/999999/{endpoint}").status_code == 404
    assert fake.calls == []


def test_database_outage_is_a_503(api, monkeypatch):
    def down(*a, **k):
        raise pyodbc.OperationalError("08001", "server not found")
    monkeypatch.setattr(db, "query", down)
    r = api.get("/api/tickets")
    assert r.status_code == 503 and "database is unavailable" in r.json()["detail"]


def test_analytics_claude_failure_is_a_clear_error(lead_api, monkeypatch):
    monkeypatch.setattr(llm_client, "aclient", AsyncRaisingClient(sdk_error(anthropic.RateLimitError, 429)))
    r = lead_api.post("/api/analytics/ask", json={"question": "how many tickets?"})
    assert r.status_code == 429 and "rate limiting" in r.json()["detail"]


def test_health_reports_database_and_key_state(api):
    body = api.get("/api/health").json()
    assert body["database"] is True
    assert isinstance(body["anthropic_key"], bool) and body["outbound_transport"] == "mock"
