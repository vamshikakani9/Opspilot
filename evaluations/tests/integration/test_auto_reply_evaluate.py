"""evaluate_reply and the run_checks limit parameters: the pieces other channels reuse. Scripted fake AI, test database only."""
import pytest

from app import auto_reply, config, cost_cap, db
from helpers import FakeClient, message, text
from llm import client as llm_client

DOC = ("ZZ Evaluate hours", "The zzevaluate desk is open Monday to Friday, 9am to 5pm.")
TICKET = {"subject": "Evaluate hours", "body": "What are the zzevaluate desk opening hours?", "customer_email": "zz_eval@example.com", "category": "shipping"}


@pytest.fixture(autouse=True)
def _doc():
    """Adds one help document for the test and removes it afterwards."""
    db.execute("INSERT documents (title, content) VALUES (?,?)", DOC)
    yield
    db.execute("DELETE FROM documents WHERE title LIKE 'ZZ Evaluate%'")


def test_evaluate_reply_returns_the_parts_and_writes_nothing(monkeypatch):
    """A answerable question gives the reply text, its cited sources and the prompt versions, with every check recorded."""
    monkeypatch.setattr(llm_client, "client", FakeClient(message(text("The zzevaluate desk is open Monday to Friday, 9am to 5pm [1]."), stop_reason="end_turn")))
    checks: list[dict] = []
    reply, why = auto_reply.evaluate_reply(dict(TICKET), dict(TICKET), checks)
    assert why is None and reply["text"].endswith(config.AUTO_REPLY_FOOTER) and reply["order"] is None
    assert [s["title"] for s in reply["sources"]] == [DOC[0]] and reply["prompts"].startswith("auto_reply_system:")
    assert [c["key"] for c in checks] == ["cost_cap", "documents", "reply"] and all(c["passed"] for c in checks)


def test_evaluate_reply_says_why_when_no_document_matches(monkeypatch):
    """No matching document blocks with the plain reason and makes no AI call."""
    fake = FakeClient()
    monkeypatch.setattr(llm_client, "client", fake)
    other = {**TICKET, "subject": "qqqq", "body": "xyzzy plugh"}
    reply, why = auto_reply.evaluate_reply(dict(other), dict(other), [])
    assert reply is None and why == "Not sent automatically: no document matches the question" and fake.calls == []


def test_evaluate_reply_stops_at_the_cost_cap(monkeypatch):
    """With the daily cost cap reached nothing is searched or written."""
    monkeypatch.setattr(cost_cap, "reached", lambda: True)
    fake = FakeClient()
    monkeypatch.setattr(llm_client, "client", fake)
    reply, why = auto_reply.evaluate_reply(dict(TICKET), dict(TICKET), [])
    assert reply is None and "cost cap" in why and fake.calls == []


def test_run_checks_takes_another_channels_count_and_cap():
    """A caller can pass its own count for today and its own limit; the ticket defaults are unchanged without them."""
    t = {**TICKET, "id": 0, "created_via": "portal", "status": "triaged", "priority": "low", "sentiment": "neutral", "intent": "informational",
         "intent_confidence": 0.95, "is_english": True, "injection_suspected": False, "customer_user_id": None, "action_intent": None, "customer_email": "zz_eval@example.com"}
    limit = lambda **kw: next(c for c in auto_reply.run_checks(t, **kw) if c["key"] == "limit")  # noqa: E731
    assert limit()["passed"] is True
    assert limit(today=10, cap=10)["passed"] is False and limit(today=9, cap=10)["passed"] is True
    assert "already has 10 automatic replies" in limit(today=10, cap=10)["text"]
