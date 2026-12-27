"""Triage retries once when Claude's classification is invalid (BR-03). Scripted fake Claude, real database."""
import pytest

from app import agent, batch, db
from helpers import FakeClient, RaisingClient, message, text, tool_use
from llm import client as llm_client
from llm.errors import AIError

GOOD = {"category": "billing", "priority": "high", "sentiment": "negative", "summary": "Charged twice."}
BAD_CATEGORY = {**GOOD, "category": "nonsense"}
NO_TOOL = message(text("It looks like billing."), stop_reason="end_turn")


def reply(payload):
    return message(tool_use("record_triage", payload))


def _ticket(tid):
    return db.query("SELECT category, priority, status FROM tickets WHERE id=?", (tid,))[0]


def _actions(tid):
    return [r["action"] for r in db.query("SELECT action FROM audit_log WHERE ticket_id=? ORDER BY id", (tid,))]


@pytest.mark.parametrize("first", [reply(BAD_CATEGORY), reply({"category": "billing", "priority": "low"}), NO_TOOL],
                         ids=["bad value", "missing field", "no tool call"])
def test_a_valid_second_answer_is_used(make_ticket, monkeypatch, first):
    tid = make_ticket()
    fake = FakeClient(first, reply(GOOD))
    monkeypatch.setattr(llm_client, "client", fake)
    result = agent.triage(tid)
    assert result["category"] == "billing" and len(fake.calls) == 2
    assert _ticket(tid) == {"category": "billing", "priority": "high", "status": "triaged"}


def test_the_retry_sends_the_same_request(make_ticket, monkeypatch):
    tid = make_ticket()
    fake = FakeClient(reply(BAD_CATEGORY), reply(GOOD))
    monkeypatch.setattr(llm_client, "client", fake)
    agent.triage(tid)
    assert fake.calls[0] == fake.calls[1]


def test_a_valid_first_answer_makes_one_call_and_no_retry_step(make_ticket, monkeypatch):
    tid = make_ticket()
    fake = FakeClient(reply(GOOD))
    monkeypatch.setattr(llm_client, "client", fake)
    agent.triage(tid)
    assert len(fake.calls) == 1 and "triage_retry" not in _actions(tid)


def test_two_invalid_answers_fail_with_nothing_stored_and_only_one_retry(api, make_ticket, monkeypatch):
    tid = make_ticket()
    fake = FakeClient(reply(BAD_CATEGORY), reply(BAD_CATEGORY), reply(GOOD))     # a third answer must never be asked for
    monkeypatch.setattr(llm_client, "client", fake)
    r = api.post(f"/api/tickets/{tid}/triage")
    assert r.status_code == 502 and "valid classification" in r.json()["detail"]
    assert len(fake.calls) == 2 and _ticket(tid)["status"] == "new" and _ticket(tid)["category"] is None


def test_the_retry_is_recorded_in_the_ticket_steps(api, make_ticket, monkeypatch):
    tid = make_ticket()
    monkeypatch.setattr(llm_client, "client", FakeClient(reply(BAD_CATEGORY), reply(GOOD)))
    api.post(f"/api/tickets/{tid}/triage")
    steps = api.get(f"/api/tickets/{tid}/steps").json()
    assert [s["action"] for s in steps] == ["triage_retry", "triage", "ticket_assigned"]
    assert "asked again" in steps[0]["outcome"]


def test_both_calls_are_logged_in_usage(make_ticket, monkeypatch):
    tid = make_ticket()
    before = db.query("SELECT COUNT(*) AS n FROM api_usage WHERE feature='triage'")[0]["n"]
    monkeypatch.setattr(llm_client, "client", FakeClient(reply(BAD_CATEGORY), reply(GOOD)))
    agent.triage(tid)
    assert db.query("SELECT COUNT(*) AS n FROM api_usage WHERE feature='triage'")[0]["n"] == before + 2


@pytest.mark.parametrize("problem", [
    message(text("no"), stop_reason="refusal"),
    message(tool_use("record_triage", GOOD), stop_reason="max_tokens"),
], ids=["refusal", "cut off"])
def test_refusals_and_cut_off_answers_are_not_retried(make_ticket, monkeypatch, problem):
    tid = make_ticket()
    fake = FakeClient(problem, reply(GOOD))
    monkeypatch.setattr(llm_client, "client", fake)
    with pytest.raises(AIError):
        agent.triage(tid)
    assert len(fake.calls) == 1 and _ticket(tid)["status"] == "new"


def test_an_api_error_is_not_retried_here(make_ticket, monkeypatch):
    tid = make_ticket()
    fake = RaisingClient(TypeError("Could not resolve authentication method."))
    monkeypatch.setattr(llm_client, "client", fake)
    with pytest.raises(TypeError):
        agent.triage(tid)
    assert "triage_retry" not in _actions(tid)


def test_auto_triage_gets_the_retry_too(make_ticket, monkeypatch):
    from app import main
    monkeypatch.setattr(main, "HAS_API_KEY", True)
    tid = make_ticket()
    fake = FakeClient(reply(BAD_CATEGORY), reply(GOOD))
    monkeypatch.setattr(llm_client, "client", fake)
    main._auto_triage(tid)
    assert _ticket(tid)["status"] == "triaged" and len(fake.calls) == 2


def test_batch_results_are_not_retried(make_ticket, monkeypatch):
    # A bad batch answer fails that ticket (it stays new for the next backlog run); no live call is made for it.
    from helpers import FakeBatchClient
    tid = make_ticket()
    monkeypatch.setattr(batch, "pending_ids", lambda: [tid])
    monkeypatch.setattr(batch, "POLL_SECONDS", 0)
    live = FakeClient(reply(GOOD))
    fake = FakeBatchClient(default=reply(BAD_CATEGORY))
    monkeypatch.setattr(llm_client, "client", fake)
    _, job = batch.start()
    batch.run(job)
    try:
        assert batch.status()["failed"] == 1 and _ticket(tid)["status"] == "new" and live.calls == []
    finally:
        db.execute("DELETE FROM triage_batches WHERE id=?", (job,))
