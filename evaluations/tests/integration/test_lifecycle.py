"""BR-32: a sent reply makes the ticket wait for the customer, who confirms, reopens (with an optional note) or lets it close itself."""
import json

import pytest

from app import agent, assignment, auto_reply, auto_send, config, db, lifecycle
from helpers import own

EMAIL = "zz_lifecycle@example.com"


@pytest.fixture
def mine(make_ticket, test_users):
    """Builds a ticket owned by the test customer, assigned to the test specialist, in the given status (default waiting_customer)."""
    def build(status="waiting_customer", **cols):
        """Creates the ticket; extra column values (times, resolved_by) are set on it."""
        tid = make_ticket("Charged twice", "I was charged twice.", EMAIL)
        base = {"customer_user_id": test_users["customer"]["id"], "status": status, "category": "billing", "priority": "low", "sentiment": "neutral"}
        base.update(cols)
        db.execute(f"UPDATE tickets SET {', '.join(k + '=?' for k in base)} WHERE id=?", (*base.values(), tid))
        own(tid, "zz_test_specialist")
        return tid
    return build


def _t(tid):
    """Reads the lifecycle columns of a ticket."""
    return db.query("SELECT status, resolved_at, resolved_by, waiting_since, reopen_note, reopened_at, assigned_to, auto_reply_state FROM tickets WHERE id=?", (tid,))[0]


def _audit(tid, action):
    """Lists a ticket's audit rows for one action."""
    return db.query("SELECT actor, detail, outcome FROM audit_log WHERE ticket_id=? AND action=? ORDER BY id", (tid, action))


def _pending(tid):
    """Adds a pending reply to a ticket and returns its id."""
    return db.execute("INSERT replies (ticket_id, draft) VALUES (?, 'Hello, here is the answer.')", (tid,))


# ------------------------------------------------------------------ a sent reply waits for the customer
def test_an_approved_reply_makes_the_ticket_wait_for_the_customer(mine, api):
    """The approve route no longer resolves: status waiting_customer, waiting_since set, no resolved time."""
    tid = mine("drafted")
    rid = _pending(tid)
    assert api.post(f"/api/replies/{rid}/approve", json={}).status_code == 200
    t = _t(tid)
    assert t["status"] == "waiting_customer" and t["waiting_since"] is not None and t["resolved_at"] is None and t["resolved_by"] is None


def test_a_ticket_with_no_customer_account_is_resolved_by_the_person(make_ticket, api):
    """An email typed by ops has no account that could confirm, so approving resolves it (resolved_by person)."""
    tid = make_ticket("Typed", "Typed by ops", EMAIL)
    db.execute("UPDATE tickets SET status='drafted' WHERE id=?", (tid,))
    own(tid, "zz_test_specialist")
    rid = _pending(tid)
    assert api.post(f"/api/replies/{rid}/approve", json={}).status_code == 200
    t = _t(tid)
    assert t["status"] == "resolved" and t["resolved_by"] == "person" and t["resolved_at"] is not None and t["waiting_since"] is None


def test_the_ops_views_carry_the_close_countdown(mine, api):
    """The ticket and the list show auto_close_seconds_left for a waiting ticket and null for others."""
    tid = mine(waiting_since="2000-01-01")
    other = mine("triaged")
    db.execute("UPDATE tickets SET waiting_since=SYSUTCDATETIME() WHERE id=?", (tid,))
    d = api.get(f"/api/tickets/{tid}").json()
    assert 0 < d["auto_close_seconds_left"] <= config.AUTO_CLOSE_MINUTES * 60
    assert api.get(f"/api/tickets/{other}").json()["auto_close_seconds_left"] is None
    assert next(t for t in api.get("/api/tickets").json() if t["id"] == tid)["auto_close_seconds_left"] is not None


# ------------------------------------------------------------------ confirm
def test_the_owner_confirms_and_the_ticket_is_resolved_by_the_customer(mine, customer_api):
    """Confirm moves waiting_customer to resolved with resolved_by customer and audits ticket_confirmed under the customer."""
    tid = mine(waiting_since="2026-01-01")
    d = customer_api.post(f"/api/portal/tickets/{tid}/confirm").json()
    t = _t(tid)
    assert t["status"] == "resolved" and t["resolved_by"] == "customer" and t["resolved_at"] is not None
    assert d["status"] == "Solved" and d["can_confirm"] is False
    (a,) = _audit(tid, "ticket_confirmed")
    assert a["actor"] == "zz_test_customer"


def test_confirm_is_owner_only_and_only_while_waiting(mine, customer_api, api, make_ticket):
    """Another customer's or unknown ticket is 404, ops users 403, and a ticket not waiting is 409 (also a second confirm)."""
    tid = mine()
    assert api.post(f"/api/portal/tickets/{tid}/confirm").status_code == 403
    assert customer_api.post("/api/portal/tickets/99999999/confirm").status_code == 404
    other = make_ticket("x", "y", "zz_other@example.com")
    assert customer_api.post(f"/api/portal/tickets/{other}/confirm").status_code == 404
    assert _t(other)["status"] != "resolved"
    open_ticket = mine("triaged")
    assert customer_api.post(f"/api/portal/tickets/{open_ticket}/confirm").status_code == 409
    assert customer_api.post(f"/api/portal/tickets/{tid}/confirm").status_code == 200
    assert customer_api.post(f"/api/portal/tickets/{tid}/confirm").status_code == 409


# ------------------------------------------------------------------ reopen
def test_reopen_while_waiting_without_a_note_keeps_the_assignee(mine, customer_api):
    """Waiting ticket reopens to triaged with the same assignee, no note, state reopened, audited with a zero note length."""
    tid = mine()
    before = _t(tid)["assigned_to"]
    assert customer_api.post(f"/api/portal/tickets/{tid}/reopen").status_code == 200
    t = _t(tid)
    assert (t["status"], t["assigned_to"], t["auto_reply_state"], t["reopen_note"]) == ("triaged", before, "reopened", None)
    assert t["waiting_since"] is None and t["reopened_at"] is not None
    (a,) = _audit(tid, "ticket_reopened")
    assert a["detail"] == f"ticket={tid} note_chars=0" and a["actor"] == "zz_test_customer"


def test_reopen_with_a_note_stores_it_for_ops_and_audits_only_its_length(mine, customer_api, api):
    """The note is stored, ops see it on the ticket, and the audit log has its length but never its text."""
    tid = mine()
    note = "The charge is still on my statement. Call me on 555-0100."
    assert customer_api.post(f"/api/portal/tickets/{tid}/reopen", json={"note": f"  {note}  "}).status_code == 200
    assert _t(tid)["reopen_note"] == note
    assert api.get(f"/api/tickets/{tid}").json()["reopen_note"] == note
    (a,) = _audit(tid, "ticket_reopened")
    assert a["detail"] == f"ticket={tid} note_chars={len(note)}" and "statement" not in json.dumps(a)


def test_the_customer_sees_every_note_they_wrote_in_order_whatever_the_status(mine, customer_api):
    """notes lists each reopen note (oldest first) to its owner, and keeps them once the ticket waits or is resolved, for the conversation."""
    tid = mine()
    assert customer_api.get(f"/api/portal/tickets/{tid}").json()["notes"] == []
    customer_api.post(f"/api/portal/tickets/{tid}/reopen", json={"note": "Still charged"})
    assert [n["text"] for n in customer_api.get(f"/api/portal/tickets/{tid}").json()["notes"]] == ["Still charged"]
    db.execute("UPDATE tickets SET status='waiting_customer' WHERE id=?", (tid,))
    customer_api.post(f"/api/portal/tickets/{tid}/reopen", json={"note": "And a second time"})
    db.execute("UPDATE tickets SET status='resolved', resolved_at=SYSUTCDATETIME() WHERE id=?", (tid,))
    assert [n["text"] for n in customer_api.get(f"/api/portal/tickets/{tid}").json()["notes"]] == ["Still charged", "And a second time"]


def test_the_note_is_limited_to_500_characters(mine, customer_api):
    """501 characters is a 422 and nothing changes; exactly 500 is accepted."""
    tid = mine()
    assert customer_api.post(f"/api/portal/tickets/{tid}/reopen", json={"note": "x" * 501}).status_code == 422
    assert _t(tid)["status"] == "waiting_customer"
    assert customer_api.post(f"/api/portal/tickets/{tid}/reopen", json={"note": "x" * 500}).status_code == 200


def test_reopen_window_after_resolved(mine, customer_api):
    """Resolved within REOPEN_DAYS reopens; resolved longer ago is 409; the window is the config value."""
    inside = mine("resolved", resolved_at=db.query("SELECT DATEADD(DAY, ?, SYSUTCDATETIME()) AS d", (-(config.REOPEN_DAYS - 1),))[0]["d"], resolved_by="customer")
    outside = mine("resolved", resolved_at=db.query("SELECT DATEADD(DAY, ?, SYSUTCDATETIME()) AS d", (-(config.REOPEN_DAYS + 1),))[0]["d"], resolved_by="customer")
    assert customer_api.post(f"/api/portal/tickets/{inside}/reopen").status_code == 200
    assert customer_api.post(f"/api/portal/tickets/{outside}/reopen").status_code == 409
    assert config.REOPEN_DAYS == 7


def test_reopen_is_owner_only(mine, customer_api, api, make_ticket):
    """Ops users get 403; someone else's or an unknown ticket is a 404."""
    tid = mine()
    assert api.post(f"/api/portal/tickets/{tid}/reopen").status_code == 403
    assert customer_api.post("/api/portal/tickets/99999999/reopen").status_code == 404
    other = make_ticket("x", "y", "zz_other@example.com")
    assert customer_api.post(f"/api/portal/tickets/{other}/reopen").status_code == 404


def test_reopen_of_an_unassigned_ticket_goes_to_needs_a_lead(mine, customer_api):
    """With no assignee the ticket is marked Needs a lead."""
    tid = mine()
    db.execute("UPDATE tickets SET assigned_to=NULL WHERE id=?", (tid,))
    assert customer_api.post(f"/api/portal/tickets/{tid}/reopen").status_code == 200
    assert db.query("SELECT assignment_source FROM tickets WHERE id=?", (tid,))[0]["assignment_source"] == "needs_lead"


def test_a_reopened_ticket_is_never_auto_replied_again(mine, customer_api):
    """The state reopened is final: consider() refuses to decide it again and makes no AI call."""
    tid = mine()
    customer_api.post(f"/api/portal/tickets/{tid}/reopen")
    assert auto_reply._claim(tid) is False


def test_the_note_is_masked_before_any_ai_sees_it(mine, customer_api):
    """The text built for the AI includes the note with emails and card numbers masked, wrapped as data."""
    tid = mine()
    customer_api.post(f"/api/portal/tickets/{tid}/reopen", json={"note": "Write to me at jo@example.com, card 4111 1111 1111 1111"})
    text = agent._ticket_for_claude(tid)
    assert "jo@example.com" not in text and "4111 1111 1111 1111" not in text and "note when they asked for more help" in text


def test_a_manual_status_change_sets_who_resolved(mine, api):
    """A person setting a ticket to resolved records resolved_by person; setting it back clears it."""
    tid = mine("triaged")
    assert api.patch(f"/api/tickets/{tid}", json={"status": "resolved"}).status_code == 200
    assert _t(tid)["resolved_by"] == "person"
    assert api.patch(f"/api/tickets/{tid}", json={"status": "triaged"}).status_code == 200
    assert _t(tid)["resolved_by"] is None


# ------------------------------------------------------------------ auto-close
def _aged(tid, minutes):
    """Pretends the ticket started waiting this many minutes ago."""
    db.execute("UPDATE tickets SET waiting_since=DATEADD(MINUTE, ?, SYSUTCDATETIME()) WHERE id=?", (-minutes, tid))


def test_auto_close_resolves_only_tickets_waiting_longer_than_the_limit(mine, monkeypatch):
    """With AUTO_CLOSE_MINUTES=60 a ticket waiting 61 minutes closes (resolved_by auto_close, audited by system); one waiting 59 does not."""
    monkeypatch.setattr(config, "AUTO_CLOSE_MINUTES", 60)
    old, young = mine(), mine()
    _aged(old, 61)
    _aged(young, 59)
    assert lifecycle.close_due() >= 1
    assert (_t(old)["status"], _t(old)["resolved_by"]) == ("resolved", "auto_close") and _t(old)["resolved_at"] is not None
    assert _t(young)["status"] == "waiting_customer"
    (a,) = _audit(old, "ticket_auto_closed")
    assert a["actor"] == "system" and "after_minutes=60" in a["detail"]


def test_auto_close_runs_once_survives_a_restart_and_skips_confirmed_or_reopened(mine, customer_api, monkeypatch):
    """The stored time is all that matters (a fresh call closes a ticket that came due while the server was down),
    the second run closes nothing, and a ticket the customer just confirmed or reopened is not closed."""
    monkeypatch.setattr(config, "AUTO_CLOSE_MINUTES", 60)
    due, confirmed, reopened = mine(), mine(), mine()
    for t in (due, confirmed, reopened):
        _aged(t, 120)
    customer_api.post(f"/api/portal/tickets/{confirmed}/confirm")
    customer_api.post(f"/api/portal/tickets/{reopened}/reopen")
    lifecycle.close_due()
    assert _t(due)["resolved_by"] == "auto_close"
    assert _t(confirmed)["resolved_by"] == "customer" and _t(reopened)["status"] == "triaged"
    assert lifecycle.close_due() == 0 and len(_audit(due, "ticket_auto_closed")) == 1


def test_a_closed_ticket_shows_closed_and_how_long_it_waited(mine, customer_api, monkeypatch):
    """The customer sees Closed and closed_after_seconds; the window to reopen still applies."""
    monkeypatch.setattr(config, "AUTO_CLOSE_MINUTES", 60)
    tid = mine()
    _aged(tid, 90)
    lifecycle.close_due()
    d = customer_api.get(f"/api/portal/tickets/{tid}").json()
    assert d["status"] == "Closed" and d["can_reopen"] is True and d["can_confirm"] is False and d["closes_in_seconds"] is None
    assert 89 * 60 <= d["closed_after_seconds"] <= 92 * 60


def test_the_waiting_ticket_tells_the_customer_how_long_is_left(mine, customer_api):
    """closes_in_seconds is the server's countdown for a waiting ticket and can_confirm is true."""
    tid = mine(waiting_since=None)
    db.execute("UPDATE tickets SET waiting_since=SYSUTCDATETIME() WHERE id=?", (tid,))
    d = customer_api.get(f"/api/portal/tickets/{tid}").json()
    assert d["can_confirm"] is True and 0 < d["closes_in_seconds"] <= config.AUTO_CLOSE_MINUTES * 60
    assert next(t for t in customer_api.get("/api/portal/tickets").json() if t["id"] == tid)["can_confirm"] is True


def test_the_poller_loop_calls_the_auto_close_job(monkeypatch):
    """The background loop that sends held replies also runs the auto-close job on every tick."""
    calls = []
    monkeypatch.setattr(auto_send, "send_due", lambda: calls.append("send"))
    monkeypatch.setattr(lifecycle, "close_due", lambda: calls.append("close"))
    ticks = iter([False, True])
    monkeypatch.setattr(auto_send._stop, "wait", lambda _s: next(ticks))
    auto_send._loop()
    assert calls == ["send", "close"]


# ------------------------------------------------------------------ capacity
def test_waiting_tickets_do_not_count_towards_a_specialists_load(mine):
    """The roster's open count (anita.ops, who has a profile) includes triaged tickets but not waiting_customer or resolved ones."""
    uid = db.query("SELECT id FROM users WHERE username='anita.ops'")[0]["id"]

    def count():
        """Reads anita's open ticket count from the roster."""
        return next(p.open_count for p in assignment.load_roster() if p.id == uid)

    def give(tid):
        """Hands a test ticket to anita."""
        own(tid, "anita.ops")
        return tid
    base = count()
    give(mine("waiting_customer"))
    give(mine("resolved"))
    assert count() == base
    give(mine("triaged"))
    assert count() == base + 1


# ------------------------------------------------------------------ config
@pytest.mark.parametrize("raw,want", [(None, 4320), ("", 4320), ("1", 1), ("20160", 20160), ("0", 4320), ("20161", 4320), ("-5", 4320), ("abc", 4320), ("1.5", 4320), (" 30 ", 30)])
def test_auto_close_minutes_parsing(raw, want):
    """A whole number from 1 to 20160 is used; anything else falls back to 4320 (3 days), never 0."""
    assert config.parse_close_minutes(raw) == want


@pytest.mark.parametrize("raw,want", [(None, 7), ("14", 14), ("0", 7), ("366", 7), ("x", 7)])
def test_reopen_days_parsing(raw, want):
    """1 to 365 days is used; anything else is 7."""
    assert config.parse_reopen_days(raw) == want
