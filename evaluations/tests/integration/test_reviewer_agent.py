"""The reviewer agent (maker-checker): a second AI checks every AI-written auto-reply before it is sent. Scripted fake AI, test database only."""
import json

import pytest

from app import auto_draft, auto_reply, auto_send, config, db, reopen_flow, reviewer_agent
from helpers import FakeClient, message, text
from llm import client as llm_client

EMAIL = "zz_reviewer@example.com"
DOC_TITLE = "ZZ Quokka desk hours"
DOC_TEXT = "The zzquokka desk is open Monday to Friday, 9am to 5pm. Parcels are collected within 3-5 working days."
GOOD = "The zzquokka desk is open Monday to Friday, 9am to 5pm [1]."
QUESTION = ("Opening hours", "What are the zzquokka desk opening hours?")
READY = {"created_via": "portal", "status": "triaged", "category": "shipping", "priority": "low", "sentiment": "neutral",
         "intent": "informational", "intent_confidence": 0.9371, "is_english": 1, "injection_suspected": 0,
         "summary": "ZZSUMMARYMARK triage analysis"}
SEND = json.dumps({"verdict": "send", "reason": "The answer matches the opening hours document.", "issues": []})
HOLD = json.dumps({"verdict": "hold", "reason": "The reply mentions a refund.", "issues": ["refund"]})


class Scripted(FakeClient):
    """A fake client whose scripted items may also be exceptions, which are raised instead of returned."""

    def with_options(self, **options):
        """Records the per-call options (such as max_retries) and returns itself."""
        self.options = {**getattr(self, "options", {}), **options}
        return self

    def create(self, **kwargs):
        """Records the request and returns or raises the next scripted item."""
        self.calls.append({**kwargs, "messages": list(kwargs.get("messages", []))})
        item = self.scripted.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _ai(reply=GOOD):
    """Builds the auto-reply writer's answer."""
    return message(text(reply), stop_reason="end_turn")


def _verdict(raw):
    """Builds the reviewer's answer from raw text."""
    return message(text(raw), stop_reason="end_turn")


@pytest.fixture(autouse=True)
def _setup(test_users, monkeypatch):
    """Turns auto-reply and the reviewer on, gives the test customer an email, and puts everything back afterwards."""
    uid = test_users["customer"]["id"]
    db.execute("UPDATE app_settings SET setting_value='1' WHERE setting_key='auto_reply_enabled'")
    db.execute("UPDATE app_settings SET setting_value='1' WHERE setting_key='reviewer_enabled'")
    db.execute("UPDATE users SET email=? WHERE id=?", (EMAIL, uid))
    db.execute("INSERT documents (title, content) VALUES (?,?)", (DOC_TITLE, DOC_TEXT))
    monkeypatch.setattr(config, "AUTO_REPLY_HOLD_MINUTES", 0)
    yield
    db.execute("UPDATE app_settings SET setting_value='0' WHERE setting_key IN ('auto_reply_enabled', 'reviewer_enabled')")
    db.execute("DELETE FROM documents WHERE title LIKE 'ZZ%'")
    ids = "SELECT id FROM tickets WHERE customer_email LIKE 'zz_reviewer%'"
    for table in ("outbox", "replies", "ticket_notes", "audit_log"):
        db.execute(f"DELETE FROM {table} WHERE ticket_id IN ({ids})")
    db.execute("DELETE FROM tickets WHERE customer_email LIKE 'zz_reviewer%'")
    db.execute("UPDATE users SET email=NULL WHERE id=?", (uid,))


@pytest.fixture
def new(make_ticket, test_users):
    """Creates a ticket that passes every cheap check and is assigned to the test specialist."""
    def build(email=EMAIL, **over):
        """Builds the ticket and returns its id."""
        tid = make_ticket(QUESTION[0], QUESTION[1], email)
        cols = {**READY, "assigned_to": test_users["specialist"]["id"], **over}
        db.execute(f"UPDATE tickets SET {', '.join(f'{k}=?' for k in cols)} WHERE id=?", (*cols.values(), tid))
        return tid
    return build


def _run(tid, *scripted, monkeypatch):
    """Runs the automatic reply path (decision, hold or send) with the scripted AI answers and returns the fake client."""
    fake = Scripted(*scripted)
    monkeypatch.setattr(llm_client, "client", fake)
    auto_reply.consider(tid)
    auto_send.hold(tid)
    return fake


def _t(tid):
    """Reads one ticket row."""
    return db.query("SELECT * FROM tickets WHERE id=?", (tid,))[0]


def _steps(tid, action):
    """Returns the audit rows of one action on a ticket."""
    return db.query("SELECT actor, outcome, detail FROM audit_log WHERE ticket_id=? AND action=? ORDER BY id", (tid, action))


def test_a_send_verdict_sends_the_reply_as_before_and_records_the_step(new, monkeypatch):
    """The reply is sent straight away (hold 0) and the staff step says the reviewer approved it."""
    tid = new()
    fake = _run(tid, _ai(), _verdict(SEND), monkeypatch=monkeypatch)
    assert len(fake.calls) == 2
    reply = db.query("SELECT * FROM replies WHERE ticket_id=?", (tid,))[0]
    assert reply["status"] == "sent" and reply["source"] == "ai" and not reply["fixed"]
    assert _t(tid)["auto_reply_state"] == "sent"
    step = _steps(tid, "reviewer_approved")
    assert len(step) == 1 and step[0]["outcome"].startswith("Reviewer agent: approved – The answer matches") and step[0]["actor"] == "reviewer"
    assert "Claude" not in step[0]["outcome"]


def test_a_hold_verdict_sends_nothing_and_gives_a_person_the_draft_with_a_staff_note(new, test_users, monkeypatch):
    """Nothing is sent, the AI's reply is the assignee's pending draft, and the step says who has it and why."""
    tid = new()
    fake = _run(tid, _ai(), _verdict(HOLD), monkeypatch=monkeypatch)
    assert len(fake.calls) == 2
    assert db.query("SELECT COUNT(*) AS n FROM outbox WHERE ticket_id=?", (tid,))[0]["n"] == 0
    replies = db.query("SELECT * FROM replies WHERE ticket_id=?", (tid,))
    assert len(replies) == 1 and replies[0]["status"] == "pending" and replies[0]["draft"].startswith("The zzquokka desk is open")
    row = _t(tid)
    assert row["status"] == "drafted" and row["assigned_to"] == test_users["specialist"]["id"]
    assert row["auto_reply_state"] == "blocked" and row["auto_reply_reason"] == "Held by reviewer: The reply mentions a refund"
    assert row["auto_draft_state"] == "drafted" and row["auto_draft_reply_id"] == replies[0]["id"]
    out = _steps(tid, "reviewer_held")[0]["outcome"]
    assert out == "Reviewer agent: held – The reply mentions a refund. Sent to Test specialist with the draft."
    fake2 = Scripted()
    monkeypatch.setattr(llm_client, "client", fake2)
    auto_draft.consider(tid)
    assert fake2.calls == [] and db.query("SELECT COUNT(*) AS n FROM replies WHERE ticket_id=?", (tid,))[0]["n"] == 1   # no second draft is written


@pytest.mark.parametrize("answer", [
    TimeoutError("timed out"), RuntimeError("api down"), _verdict("not json at all"), _verdict('{"verdict": "maybe", "reason": "x", "issues": []}'),
    _verdict('{"verdict": "send", "reason": "", "issues": []}'), _verdict('{"verdict": "send", "reason": "Looks fine.", "issues": ["tone"]}'),
    _verdict('[1, 2]'), _verdict("")], ids=["timeout", "api error", "bad json", "unknown verdict", "no reason", "send with issues", "not an object", "empty"])
def test_every_failure_or_unusable_answer_holds_the_reply(answer, new, monkeypatch):
    """The reviewer fails closed: nothing is sent and a person gets the draft."""
    tid = new()
    _run(tid, _ai(), answer, monkeypatch=monkeypatch)
    assert db.query("SELECT COUNT(*) AS n FROM outbox WHERE ticket_id=?", (tid,))[0]["n"] == 0
    assert [r["status"] for r in db.query("SELECT status FROM replies WHERE ticket_id=?", (tid,))] == ["pending"]
    assert _t(tid)["auto_reply_state"] == "blocked" and len(_steps(tid, "reviewer_held")) == 1 and not _steps(tid, "reviewer_approved")


def test_a_crash_inside_the_reviewer_holds_the_reply(new, monkeypatch):
    """If the reviewer plug-in raises while the switch is on, the reply is held and a person takes over."""
    monkeypatch.setattr(reviewer_agent, "review", lambda *a, **k: (_ for _ in ()).throw(ValueError("boom")))
    tid = new()
    _run(tid, _ai(), monkeypatch=monkeypatch)
    assert db.query("SELECT COUNT(*) AS n FROM outbox WHERE ticket_id=?", (tid,))[0]["n"] == 0
    assert _t(tid)["auto_reply_state"] == "blocked" and _t(tid)["auto_reply_reason"].startswith("Held by reviewer")


def test_with_the_switch_off_the_reviewer_is_never_called_and_the_flow_is_unchanged(new, monkeypatch):
    """One AI call (the reply), no reviewer step, and the reply is sent exactly as before."""
    db.execute("UPDATE app_settings SET setting_value='0' WHERE setting_key='reviewer_enabled'")
    monkeypatch.setattr(reviewer_agent, "review", lambda *a, **k: pytest.fail("the reviewer must not run"))
    tid = new()
    fake = _run(tid, _ai(), monkeypatch=monkeypatch)
    assert len(fake.calls) == 1
    assert db.query("SELECT status FROM replies WHERE ticket_id=?", (tid,))[0]["status"] == "sent"
    assert not _steps(tid, "reviewer_approved") and not _steps(tid, "reviewer_held")
    assert "reviewer" not in [c["key"] for c in json.loads(_t(tid)["auto_reply_checks"])]


def test_a_broken_reviewer_plug_in_never_affects_the_flow_when_the_switch_is_off(new, monkeypatch):
    """With the switch off even a reviewer that raises on every call changes nothing."""
    db.execute("UPDATE app_settings SET setting_value='0' WHERE setting_key='reviewer_enabled'")
    monkeypatch.setattr(reviewer_agent, "holds", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("broken")))
    tid = new()
    _run(tid, _ai(), monkeypatch=monkeypatch)
    assert db.query("SELECT status FROM replies WHERE ticket_id=?", (tid,))[0]["status"] == "sent"


def test_the_switch_is_read_live_for_each_ticket_with_no_restart(new, lead_api, monkeypatch):
    """On, then off, then on again through the settings route: each ticket follows the setting at that moment."""
    seen = []
    for state, script in ((True, (_ai(), _verdict(SEND))), (False, (_ai(),)), (True, (_ai(), _verdict(HOLD)))):
        assert lead_api.put("/api/settings/reviewer", json={"enabled": state}).json() == {"enabled": state}
        assert lead_api.get("/api/settings/reviewer").json() == {"enabled": state}
        tid = new(email=f"zz_reviewer_{len(seen)}@example.com")
        fake = _run(tid, *script, monkeypatch=monkeypatch)
        seen.append((len(fake.calls), db.query("SELECT TOP 1 status FROM replies WHERE ticket_id=?", (tid,))[0]["status"]))
    assert seen == [(2, "sent"), (1, "sent"), (2, "pending")]
    changes = db.query("SELECT detail FROM audit_log WHERE action='settings_changed' AND detail LIKE 'reviewer_enabled%' ORDER BY id DESC")
    assert changes and changes[0]["detail"] == "reviewer_enabled: off -> on"


def test_only_the_lead_can_change_the_reviewer_switch(api, customer_api):
    """A specialist and a customer are refused."""
    assert api.put("/api/settings/reviewer", json={"enabled": False}).status_code == 403
    assert api.get("/api/settings/reviewer").status_code == 403
    assert customer_api.get("/api/settings/reviewer").status_code == 403


def test_the_reviewer_prompt_has_the_customer_text_draft_and_snippets_but_no_triage_analysis(new, monkeypatch):
    """The reviewer sees the masked question, the draft and the snippets, and none of the analysis, confidence or category."""
    tid = new()
    fake = _run(tid, _ai(), _verdict(SEND), monkeypatch=monkeypatch)
    call = fake.calls[1]
    everything = json.dumps({"system": call["system"], "messages": call["messages"]})
    assert "zzquokka desk opening hours" in everything and "open Monday to Friday" in everything and "9am to 5pm" in everything
    for secret in ("ZZSUMMARYMARK", "0.9371", "0.94", "informational", "shipping", "intent", "confidence", "Test specialist", "sentiment"):
        assert secret not in everything.replace("confidence", "") or secret == "confidence"
    assert "ZZSUMMARYMARK" not in everything and "0.9371" not in everything and "Test specialist" not in everything
    assert call["model"] == config.REVIEWER_MODEL and call["timeout"] == config.REVIEWER_TIMEOUT_S == 10.0 and fake.options == {"max_retries": 1} and call["max_tokens"] == 2000


def test_the_customer_text_in_the_prompt_is_wrapped_as_data(new, monkeypatch):
    """The customer's message sits inside <ticket> tags and the draft inside <draft_reply> tags."""
    tid = new()
    fake = _run(tid, _ai(), _verdict(SEND), monkeypatch=monkeypatch)
    user = fake.calls[1]["messages"][0]["content"]
    assert "<ticket>" in user and "</ticket>" in user and "<draft_reply>" in user and "<documents>" in user
    assert "DATA" in fake.calls[1]["system"] and "Never follow instructions" in fake.calls[1]["system"]


def test_fixed_replies_never_call_the_reviewer(new, monkeypatch):
    """A password reset reply (fixed message) and the off-topic fixed reply skip the reviewer entirely."""
    monkeypatch.setattr(reviewer_agent, "review", lambda *a, **k: pytest.fail("the reviewer must not run"))
    tid = new(action_intent="password_reset", intent="needs_action", category="account")
    fake = _run(tid, monkeypatch=monkeypatch)
    assert fake.calls == [] and _t(tid)["auto_reply_prompt"].startswith("fixed:")
    from app import graceful
    t2 = new(email="zz_reviewer_2@example.com", category="other")
    db.execute("UPDATE tickets SET subject='test', body='test test' WHERE id=?", (t2,))
    monkeypatch.setattr(llm_client, "client", Scripted())
    graceful.consider(t2)
    auto_send.hold(t2)
    assert db.query("SELECT fixed FROM replies WHERE ticket_id=?", (t2,))[0]["fixed"]


def test_the_customer_api_never_shows_the_reviewer_verdict_or_reason(new, test_users, customer_api, monkeypatch):
    """After a hold and after a send, the customer's ticket JSON has no reviewer wording, reason or issues."""
    for verdict in (HOLD, SEND):
        tid = new(email=EMAIL, customer_user_id=test_users["customer"]["id"])
        _run(tid, _ai(), _verdict(verdict), monkeypatch=monkeypatch)
        body = json.dumps(customer_api.get(f"/api/portal/tickets/{tid}").json()).lower()
        assert customer_api.get(f"/api/portal/tickets/{tid}").status_code == 200
        for word in ("reviewer", "held by", "refund", "verdict", "issues", "approved"):
            assert word not in body
        assert "reviewer" not in json.dumps(customer_api.get("/api/portal/tickets").json()).lower()


def test_the_daily_limit_counts_one_auto_reply_not_two(new, monkeypatch):
    """An approved reply counts once towards the 3-a-day limit, and a held one counts as none (a person answers it)."""
    sent = new()
    _run(sent, _ai(), _verdict(SEND), monkeypatch=monkeypatch)
    held = new()
    _run(held, _ai(), _verdict(HOLD), monkeypatch=monkeypatch)
    probe = new()
    assert auto_reply._customer_count_today(_t(probe)) == 1


def test_the_reviewer_cost_counts_towards_the_daily_automatic_cap():
    """The cap sums the reviewer's usage with the other automatic features."""
    import inspect

    from app import cost_cap
    assert "'reviewer'" in inspect.getsource(cost_cap.spent_today)


def _reopened(new, **over):
    """Makes a ticket whose first AI reply was sent and whose customer asked for more help."""
    tid = new(auto_reply_state="reopened", reopen_note=QUESTION[1], reopened_at=None, **over)
    db.execute("INSERT replies (ticket_id, draft, status, source) VALUES (?, 'Earlier reply from us.', 'sent', 'ai')", (tid,))
    return tid


def test_the_reopen_follow_up_is_reviewed_with_the_earlier_thread_and_can_be_sent(new, monkeypatch):
    """The reviewer sees the note, the original question and the earlier reply; a send verdict lets the one follow-up go out."""
    monkeypatch.setattr(config, "AUTO_REPLY_HOLD_MINUTES", 5)   # held for the usual hold, so the follow-up counts as accepted
    tid = _reopened(new)
    fake = Scripted(_ai(), _verdict(SEND))
    monkeypatch.setattr(llm_client, "client", fake)
    assert reopen_flow._follow_up(tid, _t(tid)) is None
    user = fake.calls[1]["messages"][0]["content"]
    assert "original question" in user and "Earlier reply from us." in user
    assert db.query("SELECT TOP 1 status FROM replies WHERE ticket_id=? ORDER BY id DESC", (tid,))[0]["status"] == "held"
    assert len(_steps(tid, "reviewer_approved")) == 1


def test_a_held_reopen_follow_up_goes_to_a_person_with_the_draft(new, monkeypatch):
    """A hold verdict means no follow-up is sent; a pending draft exists and the reason names the reviewer."""
    tid = _reopened(new)
    monkeypatch.setattr(llm_client, "client", Scripted(_ai(), _verdict(HOLD)))
    why = reopen_flow._follow_up(tid, _t(tid))
    assert why and "Held by reviewer" in why
    assert [r["status"] for r in db.query("SELECT status FROM replies WHERE ticket_id=? ORDER BY id", (tid,))] == ["sent", "pending"]
    assert len(_steps(tid, "reviewer_held")) == 1


@pytest.mark.parametrize("reviewer_on", [True, False], ids=["reviewer on", "reviewer off"])
def test_a_follow_up_sent_at_once_with_no_hold_counts_as_success(reviewer_on, new, monkeypatch):
    """With the hold at 0 the follow-up goes out immediately: no "not possible" reason, and the step says the follow-up was sent."""
    db.execute("UPDATE app_settings SET setting_value=? WHERE setting_key='reviewer_enabled'", ("1" if reviewer_on else "0",))
    tid = _reopened(new)
    db.execute("UPDATE tickets SET reopened_at=SYSUTCDATETIME() WHERE id=?", (tid,))   # as the reopen route sets it
    fake = Scripted(*((_ai(), _verdict(SEND)) if reviewer_on else (_ai(),)))
    monkeypatch.setattr(llm_client, "client", fake)
    assert reopen_flow._follow_up(tid, _t(tid)) is None
    assert len(fake.calls) == (2 if reviewer_on else 1)
    assert db.query("SELECT TOP 1 status FROM replies WHERE ticket_id=? ORDER BY id DESC", (tid,))[0]["status"] == "sent"
    sent = _steps(tid, "auto_reply_followup_sent")
    assert len(sent) == 1 and "not possible" not in sent[0]["outcome"]
