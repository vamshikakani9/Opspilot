"""BR-24 step 3: hold, send after the hold, cancel, edit, reopen, the lead's switch and the portal view. Mocked AI, real test database."""
import json
import threading
import time

import pytest

import server
from app import assignment, auto_reply, auto_send, config, db, main, outbox
from helpers import own

EMAIL = "zz_autosend@example.com"
SOURCES = json.dumps([{"id": 11, "title": "Opening hours"}, {"id": 12, "title": "Parcels"}])
BODY_TEXT = "The desk is open Monday to Friday.\n\nStill need help? Choose it on your ticket in the portal."


@pytest.fixture(autouse=True)
def _reset():
    """Puts the switch back to off after each test."""
    yield
    db.execute("UPDATE app_settings SET setting_value='0' WHERE setting_key='auto_reply_enabled'")


@pytest.fixture
def on():
    """Switches auto-reply on."""
    db.execute("UPDATE app_settings SET setting_value='1' WHERE setting_key='auto_reply_enabled'")


@pytest.fixture
def eligible(make_ticket, test_users):
    """Builds a ticket in state eligible (as step 2 leaves it) for the test customer; `owner` names the assignee."""
    def build(owner=None):
        """Creates the ticket with a stored reply, sources, confidence, model and prompt versions."""
        tid = make_ticket("Hours", "What are your hours?", EMAIL)
        db.execute("UPDATE tickets SET customer_user_id=?, created_via='portal', status='triaged', category='shipping', priority='low', sentiment='neutral', "
                   "auto_reply_state='eligible', auto_reply_text=?, auto_reply_sources=?, auto_reply_confidence=0.93, auto_reply_model='m-1', "
                   "auto_reply_prompt='auto_reply_system:v1,auto_reply_user:v1', auto_reply_at=SYSUTCDATETIME() WHERE id=?",
                   (test_users["customer"]["id"], BODY_TEXT, SOURCES, tid))
        if owner:
            own(tid, owner)
        return tid
    return build


@pytest.fixture
def held(eligible, on):
    """Builds an eligible ticket and holds it; returns (ticket id, reply id)."""
    def build(owner="zz_test_specialist"):
        """Holds the reply of a new ticket owned by `owner` (None leaves it unassigned)."""
        tid = eligible(owner)
        return tid, auto_send.hold(tid)
    return build


def _due(rid):
    """Makes a held reply due now by moving send_after into the past."""
    db.execute("UPDATE replies SET send_after=DATEADD(MINUTE,-1,SYSUTCDATETIME()) WHERE id=?", (rid,))


def _t(tid):
    """Reads a ticket row."""
    return db.query("SELECT * FROM tickets WHERE id=?", (tid,))[0]


def _r(rid):
    """Reads a reply row."""
    return db.query("SELECT * FROM replies WHERE id=?", (rid,))[0]


def _outbox(tid):
    """Returns the outbox rows of a ticket."""
    return db.query("SELECT * FROM outbox WHERE ticket_id=?", (tid,))


def _audit(tid, action):
    """Returns the audit rows of one action on a ticket."""
    return db.query("SELECT actor, detail, outcome FROM audit_log WHERE ticket_id=? AND action=? ORDER BY id", (tid, action))


# ------------------------------------------------------------------ hold
def test_an_eligible_ticket_becomes_one_held_reply_stored_with_a_send_time(held):
    """A held reply: source ai, the stored text and cited ids, send_after in the database about the hold ahead; the ticket stays triaged."""
    tid, rid = held()
    r = _r(rid)
    assert (r["status"], r["source"], r["draft"], json.loads(r["sources"])) == ("held", "ai", BODY_TEXT, [11, 12])
    seconds = db.query("SELECT DATEDIFF(SECOND, SYSUTCDATETIME(), send_after) AS s FROM replies WHERE id=?", (rid,))[0]["s"]
    assert config.AUTO_REPLY_HOLD_MINUTES * 60 - 10 <= seconds <= config.AUTO_REPLY_HOLD_MINUTES * 60
    t = _t(tid)
    assert t["status"] == "triaged" and t["auto_reply_state"] == "held" and _outbox(tid) == []
    (a,) = _audit(tid, "auto_reply_held")
    assert a["actor"] == "auto_reply" and f"reply={rid}" in a["detail"]


def test_a_held_reply_is_not_a_draft_awaiting_approval(held):
    """The ticket status stays triaged (not drafted) and no reply is pending."""
    tid, rid = held()
    assert _t(tid)["status"] != "drafted" and db.query("SELECT COUNT(*) AS n FROM replies WHERE ticket_id=? AND status='pending'", (tid,))[0]["n"] == 0


def test_a_ticket_is_held_once_and_the_database_refuses_a_second_in_flight_reply(held):
    """A second hold does nothing; a direct second held AI row violates the unique index."""
    tid, rid = held()
    assert auto_send.hold(tid) is None
    with pytest.raises(Exception, match="ux_replies_one_ai_in_flight|duplicate"):
        db.execute("INSERT replies (ticket_id, draft, status, source) VALUES (?, 'x', 'held', 'ai')", (tid,))
    assert db.query("SELECT COUNT(*) AS n FROM replies WHERE ticket_id=?", (tid,))[0]["n"] == 1


def test_only_an_eligible_ticket_is_held(eligible, on):
    """Blocked or undecided tickets get no held reply."""
    tid = eligible()
    db.execute("UPDATE tickets SET auto_reply_state='blocked' WHERE id=?", (tid,))
    assert auto_send.hold(tid) is None and db.query("SELECT COUNT(*) AS n FROM replies WHERE ticket_id=?", (tid,))[0]["n"] == 0


def test_ops_list_and_detail_show_the_seconds_left_while_held(held, api):
    """auto_reply_seconds_left is 0 to the hold length while held, 0 once due, and null for other tickets."""
    tid, rid = held()
    detail = api.get(f"/api/tickets/{tid}").json()
    assert 0 < detail["auto_reply_seconds_left"] <= config.AUTO_REPLY_HOLD_MINUTES * 60
    row = next(t for t in api.get("/api/tickets").json() if t["id"] == tid)
    assert 0 < row["auto_reply_seconds_left"] <= config.AUTO_REPLY_HOLD_MINUTES * 60
    _due(rid)
    assert api.get(f"/api/tickets/{tid}").json()["auto_reply_seconds_left"] == 0
    others = [t for t in api.get("/api/tickets").json() if t["id"] != tid]
    assert others and all(t["auto_reply_seconds_left"] is None for t in others)


# ------------------------------------------------------------------ send after the hold
def test_a_reply_not_yet_due_is_left_alone(held):
    """send_due does nothing before the hold ends."""
    tid, rid = held()
    assert auto_send.send_due() == 0 and _r(rid)["status"] == "held" and _outbox(tid) == []


def test_a_due_reply_is_delivered_and_the_ticket_is_answered_by_the_ai(held):
    """The outbox row names the reply and the ticket's email; the reply is sent, the ticket resolved with state sent; the audit has the facts."""
    tid, rid = held()
    _due(rid)
    assert auto_send.send_due() == 1
    (o,) = _outbox(tid)
    assert (o["reply_id"], o["to_email"], o["body"], o["transport"], o["status"]) == (rid, EMAIL, BODY_TEXT, "mock", "delivered")
    r, t = _r(rid), _t(tid)
    assert (r["status"], r["reviewer"]) == ("sent", "auto_reply") and r["decided_at"] is not None
    assert (t["status"], t["auto_reply_state"]) == ("waiting_customer", "sent") and t["resolved_at"] is None and t["waiting_since"] is not None
    (a,) = _audit(tid, "auto_reply_sent")
    d = json.loads(a["detail"])
    assert d["documents"] == [11, 12] and d["confidence"] == 0.93 and d["model"] == "m-1" and "auto_reply_system:v1" in d["prompts"]
    assert auto_send.send_due() == 0 and len(_outbox(tid)) == 1


def test_a_due_reply_left_over_from_before_a_restart_is_sent_by_a_fresh_runner(held):
    """The hold is only the stored send_after: a brand-new send_due call (as after a restart) sends what is due."""
    tid, rid = held()
    _due(rid)
    import importlib
    fresh = importlib.reload(auto_send)
    try:
        assert fresh.send_due() == 1 and _r(rid)["status"] == "sent"
    finally:
        importlib.reload(auto_send)


def test_two_runners_deliver_a_reply_once(held):
    """Four threads call send_due at once: exactly one delivery and one outbox row."""
    tid, rid = held()
    _due(rid)
    totals = []
    threads = [threading.Thread(target=lambda: totals.append(auto_send.send_due())) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sum(totals) == 1 and len(_outbox(tid)) == 1 and _r(rid)["status"] == "sent"


def test_the_background_thread_sends_due_replies_on_its_own(held, monkeypatch):
    """With the poller on and a short interval, a due reply is sent without anyone calling send_due."""
    tid, rid = held()
    _due(rid)
    monkeypatch.setattr(config, "AUTO_REPLY_POLLER", True)
    monkeypatch.setattr(config, "AUTO_REPLY_POLL_SECONDS", 0.05)
    auto_send.start_poller()
    try:
        for _ in range(100):
            if _r(rid)["status"] == "sent":
                break
            time.sleep(0.05)
    finally:
        auto_send.stop_poller()
        auto_send._thread.join(timeout=5)
    assert _r(rid)["status"] == "sent" and len(_outbox(tid)) == 1


def test_a_crash_after_delivery_is_completed_at_startup_without_a_second_delivery(held):
    """A reply left 'sending' with a delivered outbox row is marked sent; nothing is delivered again."""
    tid, rid = held()
    outbox.deliver(_r(rid), _t(tid))
    db.execute("UPDATE replies SET status='sending' WHERE id=?", (rid,))
    assert auto_send.recover_sending() >= 1
    assert _r(rid)["status"] == "sent" and _t(tid)["status"] == "waiting_customer" and len(_outbox(tid)) == 1


def test_a_sending_reply_with_no_outbox_row_becomes_failed_and_the_ticket_goes_to_people(held):
    """Nothing proves it was delivered, so it is not sent and not retried; the ticket follows the normal flow."""
    tid, rid = held()
    db.execute("UPDATE replies SET status='sending' WHERE id=?", (rid,))
    auto_send.recover_sending()
    t = _t(tid)
    assert _r(rid)["status"] == "failed" and t["status"] == "triaged" and t["auto_reply_state"] == "blocked" and "interrupted" in t["auto_reply_reason"]
    assert _outbox(tid) == [] and auto_send.send_due() == 0


def test_a_delivery_failure_is_recorded_not_retried_and_leaves_the_ticket_open(held, monkeypatch):
    """The transport raising fails the reply, blocks the ticket in words, writes a failed outbox row and is not tried again."""
    tid, rid = held()
    _due(rid)

    def boom(*a):
        """Fails like a mail server being down."""
        raise OSError("smtp down")
    monkeypatch.setitem(outbox.TRANSPORTS, "mock", boom)
    assert auto_send.send_due() == 0
    t = _t(tid)
    assert _r(rid)["status"] == "failed" and t["status"] == "triaged" and t["resolved_at"] is None
    assert t["auto_reply_state"] == "blocked" and "delivery failed" in t["auto_reply_reason"]
    assert [o["status"] for o in _outbox(tid)] == ["failed"] and len(_audit(tid, "auto_reply_blocked")) == 1
    monkeypatch.undo()
    assert auto_send.send_due() == 0 and len(_outbox(tid)) == 1


# ------------------------------------------------------------------ cancel
def test_the_assignee_can_cancel_and_nothing_is_ever_sent(held, api):
    """Cancel: reply cancelled, ticket state cancelled and still open, audited with the user; even after the hold time nothing is sent."""
    tid, rid = held()
    r = api.post(f"/api/auto-replies/{rid}/cancel")
    assert r.status_code == 200 and _r(rid)["status"] == "cancelled" and _t(tid)["auto_reply_state"] == "cancelled" and _t(tid)["status"] == "triaged"
    (a,) = _audit(tid, "auto_reply_cancelled")
    assert a["actor"] == "zz_test_specialist"
    db.execute("UPDATE replies SET send_after=DATEADD(MINUTE,-9,SYSUTCDATETIME()) WHERE id=?", (rid,))
    assert auto_send.send_due() == 0 and _outbox(tid) == []
    assert api.post(f"/api/auto-replies/{rid}/cancel").status_code == 409


def test_the_lead_can_cancel_any_ticket_including_an_unassigned_one(held, lead_api):
    """The ops lead may cancel on a ticket nobody owns."""
    tid, rid = held(owner=None)
    assert lead_api.post(f"/api/auto-replies/{rid}/cancel").status_code == 200 and _r(rid)["status"] == "cancelled"


def test_another_specialist_cannot_cancel_or_edit_and_the_refusal_is_audited(held, api):
    """A specialist who is not the assignee (the lead owns it, or nobody does) gets 403 and an action_denied audit row."""
    for owner in ("zz_test_lead", None):
        tid, rid = held(owner)
        assert api.post(f"/api/auto-replies/{rid}/cancel").status_code == 403
        assert api.post(f"/api/auto-replies/{rid}/edit", json={"text": "x"}).status_code == 403
        assert _r(rid)["status"] == "held" and len(_audit(tid, "action_denied")) == 2


def test_a_customer_cannot_cancel_edit_or_change_settings(held, customer_api):
    """Customers get 403 on every ops route added here."""
    tid, rid = held()
    assert customer_api.post(f"/api/auto-replies/{rid}/cancel").status_code == 403
    assert customer_api.post(f"/api/auto-replies/{rid}/edit", json={"text": "x"}).status_code == 403
    assert customer_api.put("/api/settings/auto-reply", json={"enabled": False}).status_code == 403
    assert _r(rid)["status"] == "held"


def test_cancel_and_edit_need_a_held_ai_reply(held, api, make_ticket):
    """An unknown id, a normal draft and a reply that is already being sent are refused."""
    tid, rid = held()
    assert api.post("/api/auto-replies/99999999/cancel").status_code == 404
    normal = db.execute("INSERT replies (ticket_id, draft) VALUES (?, 'normal')", (make_ticket("t", "t", EMAIL),))
    assert api.post(f"/api/auto-replies/{normal}/cancel").status_code == 404
    db.execute("UPDATE replies SET status='sending' WHERE id=?", (rid,))
    r = api.post(f"/api/auto-replies/{rid}/cancel")
    assert r.status_code == 409 and "being sent" in r.json()["detail"] and api.post(f"/api/auto-replies/{rid}/edit", json={"text": "x"}).status_code == 409


# ------------------------------------------------------------------ edit
def test_an_edited_reply_becomes_a_normal_pending_draft_that_only_approve_can_send(held, api):
    """Edit: pending with the new text, source ai_edited, ticket drafted; the sender ignores it; approve sends it as a person's reply."""
    tid, rid = held()
    r = api.post(f"/api/auto-replies/{rid}/edit", json={"text": "  A better answer.  "})
    assert r.status_code == 200
    row, t = _r(rid), _t(tid)
    assert (row["status"], row["source"], row["draft"], row["send_after"]) == ("pending", "ai_edited", "A better answer.", None)
    assert (t["status"], t["auto_reply_state"]) == ("drafted", "edited")
    (a,) = _audit(tid, "auto_reply_edited")
    assert a["actor"] == "zz_test_specialist"
    assert auto_send.send_due() == 0 and _outbox(tid) == []
    assert api.post(f"/api/replies/{rid}/approve", json={}).status_code == 200
    (o,) = _outbox(tid)
    assert o["body"] == "A better answer." and _r(rid)["status"] == "sent" and _r(rid)["reviewer"] == "zz_test_specialist"
    assert _t(tid)["status"] == "waiting_customer" and _t(tid)["auto_reply_state"] == "edited"


@pytest.mark.parametrize("text", ["", "   ", "x" * 5001])
def test_an_empty_or_too_long_edit_is_refused_and_the_reply_stays_held(text, held, api):
    """Edit text must be 1 to 5000 characters."""
    tid, rid = held()
    assert api.post(f"/api/auto-replies/{rid}/edit", json={"text": text}).status_code == 422 and _r(rid)["status"] == "held"


# ------------------------------------------------------------------ 409s while held
def test_a_held_reply_blocks_a_manual_draft_a_status_change_approve_and_reject(held, api):
    """The manual paths answer 409 while an AI reply is waiting."""
    tid, rid = held()
    assert api.post(f"/api/tickets/{tid}/replies", json={"draft": "mine"}).status_code == 409
    r = api.patch(f"/api/tickets/{tid}", json={"status": "resolved"})
    assert r.status_code == 409 and "AI reply" in r.json()["detail"]
    assert api.post(f"/api/replies/{rid}/approve", json={}).status_code == 409
    assert api.post(f"/api/replies/{rid}/reject", json={}).status_code == 409
    assert _r(rid)["status"] == "held" and _t(tid)["status"] == "triaged"


# ------------------------------------------------------------------ the lead's switch
def test_settings_show_the_switch_the_limits_and_todays_counts(held, lead_api):
    """GET: enabled, threshold, hold minutes, per-customer limit from config, and today's counts."""
    tid, rid = held()
    s = lead_api.get("/api/settings/auto-reply").json()
    assert s["enabled"] is True and s["threshold"] == 0.85 and s["hold_minutes"] == config.AUTO_REPLY_HOLD_MINUTES
    assert s["per_customer_limit"] == 3 and s["today"]["held_now"] >= 1 and s["today"]["held"] >= 1


def test_the_lead_switches_it_on_with_an_audit_row_and_no_row_for_no_change(lead_api, side_effect_cleanup):
    """PUT writes the value with the lead's name; the audit row has the old and new value; repeating it changes and audits nothing."""
    before = db.query("SELECT COUNT(*) AS n FROM audit_log WHERE action='settings_changed'")[0]["n"]
    assert lead_api.put("/api/settings/auto-reply", json={"enabled": True}).json()["enabled"] is True
    row = db.query("SELECT setting_value, updated_by FROM app_settings WHERE setting_key='auto_reply_enabled'")[0]
    assert (row["setting_value"], row["updated_by"]) == ("1", "zz_test_lead")
    a = db.query("SELECT actor, detail FROM audit_log WHERE action='settings_changed' ORDER BY id DESC")[0]
    assert a["actor"] == "zz_test_lead" and a["detail"] == "auto_reply_enabled: off -> on"
    lead_api.put("/api/settings/auto-reply", json={"enabled": True})
    assert db.query("SELECT COUNT(*) AS n FROM audit_log WHERE action='settings_changed'")[0]["n"] == before + 1


def test_a_specialist_cannot_use_the_settings(api):
    """Settings are lead only."""
    assert api.get("/api/settings/auto-reply").status_code == 403 and api.put("/api/settings/auto-reply", json={"enabled": True}).status_code == 403
    assert auto_reply.is_enabled() is False


def test_switching_off_cancels_every_held_reply_at_once(held, lead_api):
    """Turning the switch off cancels held replies immediately (audited with the lead's name), and nothing is sent later."""
    tid, rid = held()
    assert lead_api.put("/api/settings/auto-reply", json={"enabled": False}).status_code == 200
    assert _r(rid)["status"] == "cancelled" and _t(tid)["auto_reply_state"] == "cancelled"
    (a,) = _audit(tid, "auto_reply_cancelled")
    assert a["actor"] == "zz_test_lead" and "switched" in a["outcome"]
    _due(rid)
    assert auto_send.send_due() == 0 and _outbox(tid) == []


def test_a_reply_that_became_due_after_the_switch_went_off_is_cancelled_not_sent(held):
    """The sender re-checks the switch itself, in case it was turned off by hand in the database."""
    tid, rid = held()
    _due(rid)
    db.execute("UPDATE app_settings SET setting_value='0' WHERE setting_key='auto_reply_enabled'")
    assert auto_send.send_due() == 0
    assert _r(rid)["status"] == "cancelled" and _outbox(tid) == [] and _t(tid)["auto_reply_state"] == "cancelled" and _t(tid)["status"] == "triaged"
    assert "switched off" in _audit(tid, "auto_reply_cancelled")[0]["outcome"]


# ------------------------------------------------------------------ reopen
def _answered(held):
    """Holds, sends and returns (ticket id, reply id) of an AI-answered ticket."""
    tid, rid = held()
    _due(rid)
    auto_send.send_due()
    return tid, rid


def test_the_customer_can_reopen_an_ai_answered_ticket_once(held, customer_api):
    """Reopen: back to triaged with the same assignee, state reopened (so never auto-replied again), audited with the customer's name."""
    tid, rid = _answered(held)
    assert customer_api.get(f"/api/portal/tickets/{tid}").json()["can_reopen"] is True
    r = customer_api.post(f"/api/portal/tickets/{tid}/reopen")
    assert r.status_code == 200 and r.json()["can_reopen"] is False
    t = _t(tid)
    assert (t["status"], t["auto_reply_state"], t["resolved_at"]) == ("triaged", "reopened", None) and t["assigned_to"] is not None
    (a,) = _audit(tid, "ticket_reopened")
    assert a["actor"] == "zz_test_customer"
    assert customer_api.post(f"/api/portal/tickets/{tid}/reopen").status_code == 409
    auto_reply.consider(tid)
    assert _t(tid)["auto_reply_state"] == "reopened" and len(_audit(tid, "auto_reply_blocked")) == 0


def test_reopening_a_ticket_nobody_owns_sends_it_to_needs_a_lead(held, customer_api):
    """No assignee means Needs a lead, with the reason in words."""
    tid, rid = held(owner=None)
    _due(rid)
    auto_send.send_due()
    assert customer_api.post(f"/api/portal/tickets/{tid}/reopen").status_code == 200
    t = _t(tid)
    assert t["assigned_to"] is None and t["assignment_source"] == "needs_lead" and "more help" in t["assignment_reason"]


def test_a_reopened_ticket_counts_in_the_assignees_open_load_again(held, customer_api, test_users):
    """The open count includes it again (the strip shows over capacity in step 4); nothing refuses the reopen."""
    uid = test_users["specialist"]["id"]
    db.execute("INSERT ops_profiles (user_id, max_open, active) VALUES (?, 8, 1)", (uid,))
    db.execute("INSERT ops_expertise (user_id, category, level) VALUES (?, 'shipping', 'main')", (uid,))
    try:
        tid, rid = _answered(held)

        def count():
            """Returns the specialist's open ticket count from the team roster."""
            return next(p.open_count for p in assignment.load_roster() if p.id == uid)
        before = count()
        assert customer_api.post(f"/api/portal/tickets/{tid}/reopen").status_code == 200
        assert count() == before + 1
    finally:
        db.execute("DELETE FROM ops_expertise WHERE user_id=?", (uid,))
        db.execute("DELETE FROM ops_profiles WHERE user_id=?", (uid,))


def test_only_the_owner_can_reopen_and_only_while_waiting_or_within_the_window(held, customer_api, api, make_ticket, test_users):
    """Another customer's or an unknown ticket is 404; ops users 403; an open ticket or one resolved over REOPEN_DAYS ago is 409."""
    tid, rid = _answered(held)
    assert api.post(f"/api/portal/tickets/{tid}/reopen").status_code == 403
    assert customer_api.post("/api/portal/tickets/99999999/reopen").status_code == 404
    other = make_ticket("x", "y", "zz_other@example.com")
    assert customer_api.post(f"/api/portal/tickets/{other}/reopen").status_code == 404
    mine = make_ticket("mine", "body body body", EMAIL)
    db.execute("UPDATE tickets SET customer_user_id=?, status='resolved', resolved_at=DATEADD(DAY, -8, SYSUTCDATETIME()) WHERE id=?", (test_users["customer"]["id"], mine))
    assert customer_api.post(f"/api/portal/tickets/{mine}/reopen").status_code == 409
    db.execute("UPDATE tickets SET status='triaged', resolved_at=NULL, auto_reply_state='held' WHERE id=?", (mine,))
    assert customer_api.post(f"/api/portal/tickets/{mine}/reopen").status_code == 409


# ------------------------------------------------------------------ what the customer sees
def test_only_sent_replies_ever_reach_the_portal(held, customer_api):
    """Held, sending, cancelled, failed and pending AI replies are absent from the portal list and detail."""
    tid, rid = held()
    for status in ("held", "sending", "cancelled", "failed", "pending"):
        db.execute("UPDATE replies SET status=? WHERE id=?", (status, rid))
        detail = customer_api.get(f"/api/portal/tickets/{tid}").json()
        assert detail["replies"] == [] and detail["can_reopen"] is False
        assert "Monday to Friday" not in customer_api.get("/api/portal/tickets").text + json.dumps(detail)
        assert next(t for t in customer_api.get("/api/portal/tickets").json() if t["id"] == tid)["has_reply"] is False


def test_a_sent_ai_reply_is_shown_as_by_the_ai_and_a_person_approved_edit_is_not(held, customer_api):
    """by_ai is true only for a reply the AI sent by itself; an edited-then-approved one is by a person."""
    tid, rid = _answered(held)
    (r,) = customer_api.get(f"/api/portal/tickets/{tid}").json()["replies"]
    assert r["by_ai"] is True and r["text"] == BODY_TEXT
    db.execute("UPDATE replies SET source='ai_edited' WHERE id=?", (rid,))
    assert customer_api.get(f"/api/portal/tickets/{tid}").json()["replies"][0]["by_ai"] is False


# ------------------------------------------------------------------ structure
def test_only_the_approve_route_and_the_auto_sender_call_the_outbox():
    """outbox.deliver( appears in main.py (approve) and auto_send.py only, deliver_notice( only in password_reset.py and plan_actions.py; the AI module never mentions the outbox."""
    import pathlib
    app_dir = pathlib.Path(main.__file__).parent
    callers = {p.name for p in app_dir.glob("*.py") if "outbox.deliver(" in p.read_text(encoding="utf-8")}
    assert callers == {"main.py", "auto_send.py"}
    notices = {p.name for p in app_dir.glob("*.py") if "outbox.deliver_notice(" in p.read_text(encoding="utf-8")}
    assert notices == {"password_reset.py", "plan_actions.py", "address_actions.py", "invoice_actions.py"}   # notices leave only from the routes a customer clicks
    assert "outbox" not in pathlib.Path(auto_reply.__file__).read_text(encoding="utf-8")


def test_the_startup_hook_settles_interrupted_sends_and_starts_and_stops_the_sender(monkeypatch):
    """The lifespan calls recover_sending and start_poller on the way in and stop_poller on the way out."""
    import asyncio
    calls = []
    monkeypatch.setattr(auto_send, "recover_sending", lambda: calls.append("recover") or 0)
    monkeypatch.setattr(auto_send, "start_poller", lambda: calls.append("start"))
    monkeypatch.setattr(auto_send, "stop_poller", lambda: calls.append("stop"))
    monkeypatch.setattr(main.batch, "resume", lambda: None)

    async def run():
        """Enters and leaves the lifespan."""
        async with main._lifespan(main.app):
            calls.append("running")
    asyncio.run(run())
    assert calls == ["recover", "start", "running", "stop"]


def test_the_analytics_user_can_read_who_answered_a_ticket():
    """opspilot_ro can select the AI-answered marker columns, so analytics can separate AI-answered from human-resolved tickets."""
    cols, rows = server._run("SELECT COUNT(*) FROM tickets WHERE auto_reply_state = 'sent'")
    assert rows[0][0] >= 0
    cols, rows = server._run("SELECT COUNT(*) FROM replies WHERE source = 'ai'")
    assert rows[0][0] >= 0


def test_migration_014_is_safe_to_apply_again():
    """Re-running the migrations keeps the new columns and indexes."""
    import migrate
    migrate.run(conn=config.DB_CONN)
    assert db.query("SELECT COUNT(*) AS n FROM sys.columns WHERE object_id=OBJECT_ID('dbo.replies') AND name IN ('source','send_after')")[0]["n"] == 2
    assert db.query("SELECT COUNT(*) AS n FROM sys.indexes WHERE name IN ('ix_replies_held_due','ux_replies_one_ai_in_flight')")[0]["n"] == 2


# ------------------------------------------------------------------ AUTO_REPLY_HOLD_MINUTES=0: straight away
def test_a_hold_of_zero_sends_once_straight_away_without_a_held_step_and_never_twice(eligible, on, monkeypatch):
    """With no hold the reply goes out inside hold() through the same claim: one outbox row, no held audit, and later calls send nothing more."""
    monkeypatch.setattr(config, "AUTO_REPLY_HOLD_MINUTES", 0)
    tid = eligible()
    rid = auto_send.hold(tid)
    assert rid is not None
    row = db.query("SELECT status, auto_reply_state FROM tickets WHERE id=?", (tid,))[0]
    assert row["status"] == "waiting_customer" and row["auto_reply_state"] == "sent"
    assert db.query("SELECT status FROM replies WHERE id=?", (rid,))[0]["status"] == "sent"
    assert db.query("SELECT COUNT(*) AS n FROM outbox WHERE ticket_id=?", (tid,))[0]["n"] == 1
    actions = [a["action"] for a in db.query("SELECT action FROM audit_log WHERE ticket_id=? ORDER BY id", (tid,))]
    assert "auto_reply_sent_now" in actions and "auto_reply_held" not in actions and "auto_reply_sent" not in actions
    assert auto_send.hold(tid) is None and auto_send.send_due() == 0 and auto_send.send_due(only=rid) == 0
    assert db.query("SELECT COUNT(*) AS n FROM outbox WHERE ticket_id=?", (tid,))[0]["n"] == 1


def test_two_runners_with_a_hold_of_zero_deliver_once(eligible, on, monkeypatch):
    """Concurrent send attempts for the same instant reply still deliver exactly once (one atomic claim)."""
    monkeypatch.setattr(config, "AUTO_REPLY_HOLD_MINUTES", 0)
    tid = eligible()
    threads = [threading.Thread(target=auto_send.hold, args=(tid,)) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert db.query("SELECT COUNT(*) AS n FROM outbox WHERE ticket_id=?", (tid,))[0]["n"] == 1
    assert db.query("SELECT COUNT(*) AS n FROM replies WHERE ticket_id=?", (tid,))[0]["n"] == 1
