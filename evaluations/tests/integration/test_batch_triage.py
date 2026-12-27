"""Analyse all new tickets (batch triage) through the Message Batches API: one job triages every ticket still 'new' at half price.
Scripted fake batch client, real database. Ticket selection is replaced with the test's own tickets."""
import anthropic
import httpx
import pytest

from app import batch, db, main
from helpers import FakeBatchClient, message, tool_use
from llm import client as llm_client

OK = {"category": "billing", "priority": "low", "sentiment": "neutral", "summary": "A summary."}
BAD = {**OK, "category": "nonsense"}
NO_KEY = TypeError("Could not resolve authentication method. Expected api_key or auth_token to be set.")


def reply(payload=OK):
    return message(tool_use("record_triage", payload))


@pytest.fixture(autouse=True)
def _clean_jobs(monkeypatch):
    """Removes the job rows a test creates and never really sleeps while polling."""
    monkeypatch.setattr(batch, "POLL_SECONDS", 0)
    before = db.query("SELECT ISNULL(MAX(id),0) AS m FROM triage_batches")[0]["m"]
    yield
    db.execute("DELETE FROM triage_batches WHERE id>?", (before,))
    db.execute("DELETE FROM api_usage WHERE feature='triage' AND latency_ms=0 AND request_id='msg_fake_batch'")


@pytest.fixture
def tickets(make_ticket, monkeypatch):
    """Five temporary new tickets, offered to the batch as the whole backlog."""
    ids = [make_ticket(f"EVAL batch {i}", "body") for i in range(5)]
    monkeypatch.setattr(batch, "pending_ids", lambda: list(ids))
    return ids


def _fake(monkeypatch, **kw):
    fake = FakeBatchClient(default=kw.pop("default", reply()), **kw)
    monkeypatch.setattr(llm_client, "client", fake)
    return fake


def _status(tid):
    return db.query("SELECT status FROM tickets WHERE id=?", (tid,))[0]["status"]


def _go(ids=None):
    _, job = batch.start(ids)
    batch.run(job)
    return batch.status()


# ------------------------------------------------------------------ submitting
def test_all_tickets_go_in_one_batch_request_with_the_triage_settings(tickets, monkeypatch):
    fake = _fake(monkeypatch)
    state, job = batch.start()
    assert job and state["running"] is True and state["total"] == 5
    assert len(fake.created) == 1 and [r["custom_id"] for r in fake.created[0]] == [f"ticket-{t}" for t in tickets]
    params = fake.created[0][0]["params"]
    assert params["model"] and params["max_tokens"] == 2000 and params["output_config"] == {"effort": "low"}
    assert params["tools"][0]["name"] == "record_triage" and "tool_choice" not in params
    assert "<ticket>" in params["messages"][0]["content"]
    assert [_status(t) for t in tickets] == ["new"] * 5      # nothing changes until the results are collected


def test_the_submitted_text_is_masked_and_wrapped(make_ticket, monkeypatch):
    t = make_ticket("EVAL batch mask", "Card 4242 4242 4242 4242 mail me at someone@example.com")
    monkeypatch.setattr(batch, "pending_ids", lambda: [t])
    fake = _fake(monkeypatch)
    batch.start()
    content = fake.created[0][0]["params"]["messages"][0]["content"]
    assert "4242 4242" not in content and "someone@example.com" not in content


def test_a_submit_failure_creates_no_job(tickets, monkeypatch):
    _fake(monkeypatch, create_error=NO_KEY)
    before = db.query("SELECT COUNT(*) AS n FROM triage_batches")[0]["n"]
    with pytest.raises(TypeError):
        batch.start()
    assert db.query("SELECT COUNT(*) AS n FROM triage_batches")[0]["n"] == before
    batch.start([])          # and nothing is left blocking a later job


def test_deleted_tickets_are_skipped_at_submit_time(tickets, monkeypatch):
    db.execute("DELETE FROM tickets WHERE id=?", (tickets[2],))
    fake = _fake(monkeypatch)
    state, _ = batch.start()
    assert len(fake.created[0]) == 4 and state["skipped"] == 1 and state["total"] == 5


def test_an_empty_backlog_sends_nothing(monkeypatch):
    fake = _fake(monkeypatch)
    state, job = batch.start([])
    assert job is None and state["running"] is False and state["total"] == 0 and fake.created == []


def test_only_one_job_at_a_time(tickets, monkeypatch):
    _fake(monkeypatch)
    _, job = batch.start()
    with pytest.raises(batch.Busy):
        batch.start()
    batch.run(job)
    batch.start([])


# ------------------------------------------------------------------ collecting
def test_results_are_applied_and_counted(tickets, monkeypatch):
    _fake(monkeypatch)
    final = _go()
    assert (final["total"], final["done"], final["failed"], final["skipped"]) == (5, 5, 0, 0)
    assert final["running"] is False and final["finished_at"] and final["stopped_reason"] is None
    assert [_status(t) for t in tickets] == ["triaged"] * 5


def test_the_job_waits_while_claude_is_still_working_and_shows_progress(tickets, monkeypatch):
    fake = _fake(monkeypatch, polls=2)
    _, job = batch.start()
    seen = []
    real_sleep = batch.time.sleep
    monkeypatch.setattr(batch.time, "sleep", lambda s: seen.append(batch.status()))
    batch.run(job)
    monkeypatch.setattr(batch.time, "sleep", real_sleep)
    assert fake.retrievals == 3 and len(seen) == 2
    assert all(s["running"] and s["processed"] == 1 and s["done"] == 0 for s in seen)
    assert batch.status()["done"] == 5


def test_one_bad_answer_is_recorded_and_the_rest_are_kept(tickets, monkeypatch):
    _fake(monkeypatch, outcomes={f"ticket-{tickets[1]}": reply(BAD)})
    final = _go()
    assert (final["done"], final["failed"]) == (4, 1)
    assert final["errors"] == [{"ticket_id": tickets[1], "reason": "Claude did not return a valid classification. Try again."}]
    assert _status(tickets[1]) == "new" and _status(tickets[0]) == "triaged"


def test_errored_and_expired_requests_are_failures_with_a_reason(tickets, monkeypatch):
    _fake(monkeypatch, outcomes={f"ticket-{tickets[0]}": "errored", f"ticket-{tickets[1]}": "expired"})
    final = _go()
    assert (final["done"], final["failed"]) == (3, 2)
    reasons = {e["ticket_id"]: e["reason"] for e in final["errors"]}
    assert "error" in reasons[tickets[0]] and "expired" in reasons[tickets[1]]
    assert _status(tickets[0]) == "new"


def test_a_refusal_is_a_failure_not_a_triage(tickets, monkeypatch):
    _fake(monkeypatch, outcomes={f"ticket-{tickets[0]}": message(stop_reason="refusal", stop_details=None)})
    final = _go()
    assert final["failed"] == 1 and "declined" in final["errors"][0]["reason"] and _status(tickets[0]) == "new"


def test_tickets_triaged_by_hand_meanwhile_are_left_alone(tickets, monkeypatch):
    _fake(monkeypatch)
    _, job = batch.start()
    db.execute("UPDATE tickets SET status='drafted', category='other' WHERE id=?", (tickets[0],))
    db.execute("DELETE FROM tickets WHERE id=?", (tickets[1],))
    batch.run(job)
    final = batch.status()
    assert (final["done"], final["skipped"]) == (3, 2) and _status(tickets[0]) == "drafted"


def test_only_a_limited_number_of_error_details_are_kept(make_ticket, monkeypatch):
    ids = [make_ticket("EVAL e", "b") for _ in range(4)]
    monkeypatch.setattr(batch, "MAX_ERRORS_KEPT", 2)
    _fake(monkeypatch, default=reply(BAD))
    final = _go(ids)
    assert final["failed"] == 4 and len(final["errors"]) == 2


def test_usage_is_logged_at_half_price(make_ticket, monkeypatch):
    t = make_ticket("EVAL usage", "b")
    _fake(monkeypatch, default=message(tool_use("record_triage", OK), msg_id="msg_fake_batch"))
    _go([t])
    row = db.query("SELECT feature, model, input_tokens, output_tokens, cost_usd, status FROM api_usage "
                   "WHERE request_id='msg_fake_batch'")[0]
    assert (row["feature"], row["input_tokens"], row["output_tokens"], row["status"]) == ("auto_triage", 100, 50, "ok")
    # 100 in / 50 out on Sonnet 5.5: (100*2 + 50*10) / 1e6 = 0.0007, halved
    assert float(row["cost_usd"]) == pytest.approx(0.00035, abs=1e-6)


def test_the_job_is_in_the_audit_log_and_each_ticket_has_its_step(lead_api, tickets, monkeypatch):
    _fake(monkeypatch)
    lead_api.post("/api/triage/backlog")
    rows = lead_api.get("/api/audit", params={"action": "batch_triage"}).json()
    details = {}
    for r in rows:                                  # newest first: keep the latest of each action
        details.setdefault(r["action"], r["detail"])
    assert details["batch_triage_started"].startswith("tickets=5 batch=msgbatch_fake")
    assert details["batch_triage_finished"] == "done=5 failed=0 skipped=0 total=5"
    for tid in tickets:
        assert [s["action"] for s in lead_api.get(f"/api/tickets/{tid}/steps").json()] == ["triage", "ticket_assigned"]


# ------------------------------------------------------------------ giving up and resuming
def test_repeated_status_check_failures_end_the_job_with_the_batch_id(tickets, monkeypatch):
    _fake(monkeypatch, retrieve_error=RuntimeError("network down"))
    final = _go()
    assert final["running"] is False and final["done"] == 0
    assert "msgbatch_fake" in final["stopped_reason"] and [_status(t) for t in tickets] == ["new"] * 5


def test_a_job_left_unfinished_by_a_restart_is_collected_by_resume(tickets, monkeypatch):
    _fake(monkeypatch)
    batch.start()                                  # submitted, never collected: as if the server stopped
    threads = []
    real = batch.threading.Thread

    class Inline(real):
        def start(self):
            threads.append(self)
            super().start()

    monkeypatch.setattr(batch.threading, "Thread", Inline)
    batch.resume()
    for t in threads:
        t.join(timeout=30)
    assert batch.status()["done"] == 5 and [_status(t) for t in tickets] == ["triaged"] * 5


def test_resume_with_nothing_unfinished_starts_nothing(monkeypatch):
    started = []
    monkeypatch.setattr(batch.threading, "Thread", lambda **k: started.append(k))
    batch.resume()
    assert started == [] or all(k["args"] for k in started)


# ------------------------------------------------------------------ choosing the tickets
def test_pending_ids_are_only_new_tickets_oldest_first_and_capped(make_ticket, monkeypatch):
    a, b, c = (make_ticket("EVAL p", "b") for _ in range(3))
    db.execute("UPDATE tickets SET status='drafted' WHERE id=?", (b,))
    ids = batch.pending_ids()
    assert a in ids and c in ids and b not in ids and ids == sorted(ids)
    monkeypatch.setattr(batch, "MAX_PER_RUN", 2)
    assert len(batch.pending_ids()) == 2


# ------------------------------------------------------------------ the API
def test_the_api_starts_a_job_and_reports_it(lead_api, tickets, monkeypatch):
    _fake(monkeypatch)
    r = lead_api.post("/api/triage/backlog")
    assert r.status_code == 202 and r.json()["total"] == 5
    s = lead_api.get("/api/triage/backlog").json()      # the test client runs the background task before returning
    assert (s["running"], s["done"], s["total"]) == (False, 5, 5)


def test_the_api_refuses_a_second_job_while_one_is_running(lead_api, tickets, monkeypatch):
    _fake(monkeypatch)
    batch.start()
    r = lead_api.post("/api/triage/backlog")
    assert r.status_code == 409 and "already running" in r.json()["detail"]
    assert lead_api.get("/api/triage/backlog").json()["running"] is True


def test_the_api_reports_a_missing_key_as_a_readable_error_and_starts_no_job(lead_api, tickets, monkeypatch):
    _fake(monkeypatch, create_error=NO_KEY)
    r = lead_api.post("/api/triage/backlog")
    assert r.status_code == 503 and "not configured" in r.json()["detail"]
    assert lead_api.get("/api/triage/backlog").json()["running"] is False


def test_the_api_maps_a_rate_limit_from_the_submit(lead_api, tickets, monkeypatch):
    limit = anthropic.RateLimitError("slow", response=httpx.Response(429, request=httpx.Request("POST", "http://x")), body=None)
    _fake(monkeypatch, create_error=limit)
    assert lead_api.post("/api/triage/backlog").status_code == 429


def test_the_api_with_nothing_to_do_sends_nothing(lead_api, monkeypatch):
    monkeypatch.setattr(batch, "pending_ids", lambda: [])
    fake = _fake(monkeypatch)
    r = lead_api.post("/api/triage/backlog")
    assert r.status_code == 202 and r.json()["total"] == 0 and r.json()["running"] is False and fake.created == []


def test_main_exposes_the_batch_module():
    assert main.batch is batch
