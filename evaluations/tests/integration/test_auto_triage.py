"""Every new ticket is triaged in the background right after creation (scripted fake Claude, real database)."""
import importlib

import anthropic
import httpx
import pytest

from app import config, db, main
from helpers import FakeClient, RaisingClient, message, tool_use
from llm import client as llm_client

TRIAGE = {"category": "billing", "priority": "high", "sentiment": "negative", "summary": "Charged twice."}
NEW_TICKET = {"customer_email": "eval-auto@example.com", "subject": "EVAL charged twice", "body": "I was charged twice."}


@pytest.fixture
def auto_on(monkeypatch):
    """Turns automatic analysis on and pretends an API key is set (the fake client is what answers)."""
    monkeypatch.setattr(main, "AUTO_TRIAGE", True)
    monkeypatch.setattr(main, "HAS_API_KEY", True)


@pytest.fixture
def created(side_effect_cleanup):
    """Ids of tickets created through the API; they, their replies and outbox rows are removed afterwards."""
    ids = []
    yield ids
    # Also sweep by the test address: if the request itself blows up, the id was never recorded above.
    ids += [r["id"] for r in db.query("SELECT id FROM tickets WHERE customer_email=?", (NEW_TICKET["customer_email"],))]
    for tid in set(ids):
        db.execute("DELETE FROM outbox WHERE ticket_id=?", (tid,))
        db.execute("DELETE FROM replies WHERE ticket_id=?", (tid,))
        db.execute("DELETE FROM tickets WHERE id=?", (tid,))


def _create(api, created, **over):
    r = api.post("/api/tickets", json={**NEW_TICKET, **over})
    assert r.status_code == 201, r.text
    created.append(r.json()["id"])
    return r.json()


def _row(tid):
    return db.query("SELECT status, category, priority, sentiment, summary FROM tickets WHERE id=?", (tid,))[0]


def test_a_new_ticket_is_triaged_after_creation(api, created, auto_on, monkeypatch):
    fake = FakeClient(message(tool_use("record_triage", TRIAGE)))
    monkeypatch.setattr(llm_client, "client", fake)
    t = _create(api, created)
    assert t["status"] == "new" and t["category"] is None, "the response is sent before triage runs"
    assert _row(t["id"]) == {"status": "triaged", "category": "billing", "priority": "high", "sentiment": "negative", "summary": "Charged twice."}
    assert len(fake.calls) == 1 and "EVAL charged twice" in fake.calls[0]["messages"][0]["content"]


def test_the_ticket_page_steps_show_the_automatic_triage(api, created, auto_on, monkeypatch):
    monkeypatch.setattr(llm_client, "client", FakeClient(message(tool_use("record_triage", TRIAGE))))
    tid = _create(api, created)["id"]
    assert [s["action"] for s in api.get(f"/api/tickets/{tid}/steps").json()] == ["ticket_created", "triage", "ticket_assigned", "auto_draft_skipped"]


def test_it_can_be_turned_off_and_then_no_claude_call_is_made(api, created, monkeypatch):
    monkeypatch.setattr(main, "AUTO_TRIAGE", False)
    fake = FakeClient(message(tool_use("record_triage", TRIAGE)))
    monkeypatch.setattr(llm_client, "client", fake)
    tid = _create(api, created)["id"]
    assert fake.calls == [] and _row(tid)["status"] == "new"


def test_tests_run_with_it_off_by_default():
    assert config.AUTO_TRIAGE is False


@pytest.mark.parametrize("failure", [
    TypeError("Could not resolve authentication method. Expected one of api_key or auth_token to be set."),
    anthropic.RateLimitError("slow down", response=httpx.Response(429, request=httpx.Request("POST", "http://x")), body=None),
    RuntimeError("something odd"),
])
def test_a_claude_failure_never_blocks_the_ticket_and_is_recorded(api, created, auto_on, monkeypatch, failure):
    monkeypatch.setattr(llm_client, "client", RaisingClient(failure))
    t = _create(api, created)                       # still 201: the failure happens after the response
    assert _row(t["id"])["status"] == "new"
    (step,) = [s for s in api.get(f"/api/tickets/{t['id']}/steps").json() if s["action"] == "auto_triage_failed"]
    assert step["actor"] == "agent" and step["outcome"]
    assert type(failure).__name__ in step["detail"]


def test_the_recorded_reason_is_the_user_safe_message(api, created, auto_on, monkeypatch):
    monkeypatch.setattr(llm_client, "client", RaisingClient(TypeError("Could not resolve authentication method. Expected api_key")))
    tid = _create(api, created)["id"]
    step = next(s for s in api.get(f"/api/tickets/{tid}/steps").json() if s["action"] == "auto_triage_failed")
    assert step["outcome"].startswith("Claude is not configured")


def test_an_invalid_classification_is_recorded_as_a_failure_and_stores_nothing(api, created, auto_on, monkeypatch):
    monkeypatch.setattr(llm_client, "client", FakeClient(message(tool_use("record_triage", {**TRIAGE, "category": "nonsense"}))))
    tid = _create(api, created)["id"]
    assert _row(tid)["category"] is None
    assert any(s["action"] == "auto_triage_failed" for s in api.get(f"/api/tickets/{tid}/steps").json())


def test_a_ticket_already_triaged_by_hand_is_left_alone(make_ticket, monkeypatch):
    tid = make_ticket()
    db.execute("UPDATE tickets SET status='triaged', category='other' WHERE id=?", (tid,))
    fake = FakeClient(message(tool_use("record_triage", TRIAGE)))
    monkeypatch.setattr(llm_client, "client", fake)
    main._auto_triage(tid)
    assert fake.calls == [] and _row(tid)["category"] == "other"


def test_a_ticket_that_no_longer_exists_is_ignored():
    main._auto_triage(99999999)   # must simply return


def test_even_when_the_database_is_down_the_background_task_does_not_raise(monkeypatch):
    def down(*a, **k):
        raise RuntimeError("db down")
    monkeypatch.setattr(db, "query", down)
    monkeypatch.setattr(db, "audit", down)
    main._auto_triage(1)


def test_each_of_several_new_tickets_gets_its_own_triage(api, created, auto_on, monkeypatch):
    monkeypatch.setattr(llm_client, "client", FakeClient(
        *[message(tool_use("record_triage", {**TRIAGE, "category": c})) for c in ("billing", "shipping", "account")]))
    ids = [_create(api, created, subject=f"EVAL ticket {i}")["id"] for i in range(3)]
    assert [_row(i)["category"] for i in ids] == ["billing", "shipping", "account"]


def test_a_rejected_ticket_is_not_triaged(api, created, auto_on, monkeypatch):
    fake = FakeClient(message(tool_use("record_triage", TRIAGE)))
    monkeypatch.setattr(llm_client, "client", fake)
    assert api.post("/api/tickets", json={**NEW_TICKET, "customer_email": "not-an-email"}).status_code == 422
    assert fake.calls == []


def test_health_reports_whether_automatic_triage_is_on(api, monkeypatch):
    monkeypatch.setattr(main, "AUTO_TRIAGE", True)
    assert api.get("/api/health").json()["auto_triage"] is True
    monkeypatch.setattr(main, "AUTO_TRIAGE", False)
    assert api.get("/api/health").json()["auto_triage"] is False


@pytest.mark.parametrize("value,expected", [("1", True), ("true", True), ("yes", True), ("0", False), ("false", False),
                                            ("OFF", False), ("no", False), ("", False), (" 0 ", False)])
def test_the_setting_is_read_from_the_environment(monkeypatch, value, expected):
    monkeypatch.setenv("AUTO_TRIAGE", value)
    try:
        assert importlib.reload(config).AUTO_TRIAGE is expected
    finally:
        monkeypatch.undo()
        importlib.reload(config)


def test_the_default_is_on_when_nothing_is_set(monkeypatch):
    monkeypatch.delenv("AUTO_TRIAGE", raising=False)
    try:
        assert importlib.reload(config).AUTO_TRIAGE is True
    finally:
        monkeypatch.undo()
        importlib.reload(config)
