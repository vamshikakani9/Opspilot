"""After "No, I still need help": re-analysis once, one AI follow-up on the first reopen, otherwise a person with a draft. Mocked AI, real test database."""
import json

import pytest

from app import auto_reply, config, cost_cap, db, reopen_flow
from helpers import FakeClient, message, own, text, tool_use
from llm import client as llm_client

DOC = ("ZZ Quokka desk hours", "The zzquokka desk is open Monday to Friday, 9am to 5pm.")
FIRST_REPLY = "Please restart the glasses and pair them again."
NEW_QUESTION = "What are the zzquokka desk opening hours?"
TRIAGE = {"category": "shipping", "priority": "low", "sentiment": "neutral", "summary": "Asks about desk hours.", "intent": "informational",
          "intent_confidence": 0.93, "is_english": True, "injection_suspected": False}
FOLLOWUP = message(text("The zzquokka desk is open Monday to Friday, 9am to 5pm [1]."), stop_reason="end_turn")
DRAFT = message(tool_use("draft_reply", {"draft": "Thanks for the note; here is the next step.", "source_doc_ids": []}, "tu_d"))


def _triage(**over):
    """Builds the scripted re-analysis answer, with overrides for single fields."""
    return message(tool_use("record_triage", {**TRIAGE, **over}))


@pytest.fixture(autouse=True)
def _gate(monkeypatch):
    """Turns the automatic AI gate on, adds the help document, switches auto-reply on, and restores every switch afterwards."""
    monkeypatch.setattr(config, "AUTO_TRIAGE", True)
    monkeypatch.setattr(config, "HAS_API_KEY", True)
    db.execute("INSERT documents (title, content) VALUES (?,?)", DOC)
    db.execute("UPDATE app_settings SET setting_value='1' WHERE setting_key='auto_reply_enabled'")
    yield
    db.execute("UPDATE app_settings SET setting_value='0' WHERE setting_key='auto_reply_enabled'")
    db.execute("DELETE FROM documents WHERE title LIKE 'ZZ%'")
    db.execute("DELETE FROM app_settings WHERE setting_key=?", (reopen_flow.SETTING_KEY,))
    db.execute("UPDATE app_settings SET setting_value='1' WHERE setting_key='auto_draft_enabled'")


@pytest.fixture
def waiting(make_ticket, test_users):
    """A customer's ticket that was answered (a sent reply) and waits for them, assigned to the test specialist."""
    tid = make_ticket("Glasses will not pair", "They do not connect.", "zz_reopen@example.com")
    db.execute("UPDATE tickets SET customer_user_id=?, created_via='portal', status='waiting_customer', waiting_since=SYSUTCDATETIME(), category='technical', "
               "priority='low', sentiment='neutral', intent='informational', intent_confidence=0.9, is_english=1, injection_suspected=0, "
               "auto_reply_state='sent', auto_draft_state='skipped', auto_draft_reason='No automatic draft: an AI reply is being sent automatically' "
               "WHERE id=?", (test_users["customer"]["id"], tid))
    db.execute("INSERT replies (ticket_id, draft, status, source, reviewer, decided_at) VALUES (?, ?, 'sent', 'ai', 'auto_reply', SYSUTCDATETIME())", (tid, FIRST_REPLY))
    own(tid, "zz_test_specialist")
    return tid


def _install(monkeypatch, *scripted):
    """Installs a fake AI client with the scripted answers and returns it (calls are recorded)."""
    fake = FakeClient(*scripted)
    monkeypatch.setattr(llm_client, "client", fake)
    return fake


def _reopen(api, tid, note=NEW_QUESTION):
    """Presses 'No, I still need help' with a note as the customer."""
    return api.post(f"/api/portal/tickets/{tid}/reopen", json={"note": note})


def _row(tid):
    """Reads the columns these tests check."""
    return db.query("SELECT status, category, auto_reply_state, auto_reply_reason, auto_draft_state, auto_draft_reason, auto_draft_reply_id FROM tickets WHERE id=?", (tid,))[0]


def _replies(tid, status):
    """Lists a ticket's replies in one status."""
    return db.query("SELECT * FROM replies WHERE ticket_id=? AND status=? ORDER BY id", (tid, status))


def _audits(tid, action):
    """Lists a ticket's audit rows for one action."""
    return db.query("SELECT * FROM audit_log WHERE ticket_id=? AND action=? ORDER BY id", (tid, action))


def _person_with_draft(tid, reason_part):
    """Asserts a person took over: a pending draft exists, nothing is held or sent, and the reason is shown in words."""
    row = _row(tid)
    assert len(_replies(tid, "pending")) == 1 and not _replies(tid, "held") and len(_replies(tid, "sent")) == 1
    assert row["auto_draft_state"] == "drafted" and reason_part in row["auto_draft_reason"] and row["auto_draft_reply_id"] == _replies(tid, "pending")[0]["id"]
    assert "being sent automatically" not in row["auto_draft_reason"]
    assert db.query("SELECT COUNT(*) AS n FROM outbox WHERE ticket_id=?", (tid,))[0]["n"] == 0
    assert _audits(tid, "auto_draft_after_reopen")


def test_first_reopen_with_a_new_question_is_reanalysed_and_gets_one_held_follow_up_and_no_draft(waiting, customer_api, monkeypatch):
    """Triage runs on the note and earlier reply, the answer to the note is held (never sent here), and no draft is made."""
    fake = _install(monkeypatch, _triage(), FOLLOWUP)
    assert _reopen(customer_api, waiting).status_code == 200
    assert len(fake.calls) == 2
    seen = json.dumps(fake.calls[0]["messages"], default=str)
    assert FIRST_REPLY in seen and NEW_QUESTION in seen
    reply = json.dumps(fake.calls[1]["messages"], default=str)
    assert NEW_QUESTION in reply and FIRST_REPLY in reply and "They do not connect" in reply
    held = _replies(waiting, "held")
    row = _row(waiting)
    assert len(held) == 1 and held[0]["source"] == "ai" and not _replies(waiting, "pending") and row["auto_reply_state"] == "held"
    assert row["category"] == "shipping" and row["auto_draft_state"] is None
    assert db.query("SELECT COUNT(*) AS n FROM outbox WHERE ticket_id=?", (waiting,))[0]["n"] == 0
    a = _audits(waiting, "reopen_reanalysed")
    assert len(a) == 1 and "category technical to shipping" in a[0]["outcome"]


def test_the_follow_up_is_sent_only_by_the_fixed_sender_and_audited_as_a_follow_up(waiting, customer_api, monkeypatch):
    """After the hold, auto_send delivers it, the ticket waits for the customer, and the step is 'auto_reply_followup_sent'."""
    from app import auto_send
    _install(monkeypatch, _triage(), FOLLOWUP)
    _reopen(customer_api, waiting)
    db.execute("UPDATE replies SET send_after=DATEADD(MINUTE,-1,SYSUTCDATETIME()) WHERE ticket_id=? AND status='held'", (waiting,))
    auto_send.send_due()
    assert len(_replies(waiting, "sent")) == 2 and _row(waiting)["status"] == "waiting_customer"
    assert _audits(waiting, "auto_reply_followup_sent") and len(_audits(waiting, "auto_reply_sent")) == 0
    assert db.query("SELECT COUNT(*) AS n FROM outbox WHERE ticket_id=?", (waiting,))[0]["n"] == 1


def test_the_follow_up_with_no_hold_is_sent_straight_away_by_the_same_sender(waiting, customer_api, monkeypatch):
    """With AUTO_REPLY_HOLD_MINUTES=0 the one follow-up goes out right after the checks, once, with no held step."""
    monkeypatch.setattr(config, "AUTO_REPLY_HOLD_MINUTES", 0)
    _install(monkeypatch, _triage(), FOLLOWUP)
    _reopen(customer_api, waiting)
    assert len(_replies(waiting, "sent")) == 2 and not _replies(waiting, "held") and not _replies(waiting, "pending")
    assert _audits(waiting, "auto_reply_followup_sent") and not _audits(waiting, "auto_reply_held")
    assert db.query("SELECT COUNT(*) AS n FROM outbox WHERE ticket_id=?", (waiting,))[0]["n"] == 1


def test_a_second_reopen_goes_to_a_person_with_a_draft(waiting, customer_api, monkeypatch):
    """The AI gets one follow-up per ticket: after an earlier reopen the same new question gets a draft, not an auto-reply."""
    db.audit("someone", "ticket_reopened", f"ticket={waiting}", ticket_id=waiting)
    fake = _install(monkeypatch, _triage(), DRAFT)
    _reopen(customer_api, waiting)
    assert len(fake.calls) == 2
    _person_with_draft(waiting, "Second request for help: a person takes over")


@pytest.mark.parametrize("note", ["That did not help", "They do not connect, please help", "", "My glasses do not connect"])
def test_a_repeated_question_or_a_plain_it_did_not_help_goes_to_a_person(note, waiting, customer_api, monkeypatch):
    """A note that repeats the original question, or only says the answer failed, is never answered by the AI again."""
    _install(monkeypatch, _triage(), DRAFT)
    _reopen(customer_api, waiting, note)
    _person_with_draft(waiting, "repeats the original question or only says the answer did not help")


def test_a_failed_check_goes_to_a_person_with_the_reason(waiting, customer_api, monkeypatch):
    """A negative re-analysis fails an existing auto-reply check: a draft is made and the reason names the check in words."""
    _install(monkeypatch, _triage(sentiment="negative"), DRAFT)
    _reopen(customer_api, waiting)
    row = _row(waiting)
    assert row["auto_reply_state"] == "blocked" and "customer sounds upset" in row["auto_reply_reason"]
    _person_with_draft(waiting, "customer sounds upset")


def test_a_missing_help_document_goes_to_a_person(waiting, customer_api, monkeypatch):
    """With no matching help document the follow-up is blocked before any reply is written, and a person gets a draft."""
    monkeypatch.setattr(auto_reply.search, "search", lambda *a, **k: [])
    fake = _install(monkeypatch, _triage(), DRAFT)
    _reopen(customer_api, waiting)
    assert len(fake.calls) == 2
    _person_with_draft(waiting, "no document matches")


def test_with_the_switch_off_every_reopen_goes_to_a_person(waiting, customer_api, lead_api, monkeypatch):
    """The lead's switch (audited) turns the follow-up off; the first reopen then gets a draft."""
    assert lead_api.put("/api/settings/reopen-followup", json={"enabled": False}).json() == {"enabled": False}
    fake = _install(monkeypatch, _triage(), DRAFT)
    _reopen(customer_api, waiting)
    assert len(fake.calls) == 2
    _person_with_draft(waiting, "AI follow-up after a reopen is switched off")


def test_the_switch_is_on_by_default_in_development_and_lead_only(api, lead_api, customer_api):
    """Default on here (ENV=development), readable and changeable only by the ops lead, and every change writes an audit row."""
    assert lead_api.get("/api/settings/reopen-followup").json() == {"enabled": True}
    assert api.get("/api/settings/reopen-followup").status_code == 403 and customer_api.put("/api/settings/reopen-followup", json={"enabled": False}).status_code == 403
    before = db.query("SELECT COUNT(*) AS n FROM audit_log WHERE action='settings_changed' AND detail LIKE 'reopen_followup_enabled%'")[0]["n"]
    lead_api.put("/api/settings/reopen-followup", json={"enabled": False})
    assert db.query("SELECT COUNT(*) AS n FROM audit_log WHERE action='settings_changed' AND detail LIKE 'reopen_followup_enabled%'")[0]["n"] == before + 1


def test_a_double_click_runs_nothing_twice(waiting, customer_api, monkeypatch):
    """The second press is refused with 409 and makes no AI call, so there is one re-analysis, one reply and no draft."""
    fake = _install(monkeypatch, _triage(), FOLLOWUP)
    assert _reopen(customer_api, waiting).status_code == 200
    assert _reopen(customer_api, waiting).status_code == 409
    assert len(fake.calls) == 2 and len(_replies(waiting, "held")) == 1 and not _replies(waiting, "pending")
    assert len(_audits(waiting, "reopen_reanalysed")) == 1


def test_the_cost_cap_skips_the_reanalysis_and_the_draft(waiting, customer_api, monkeypatch):
    """At the daily cost cap no AI call is made; the ticket page shows the cap as the reason there is no draft."""
    monkeypatch.setattr(cost_cap, "reached", lambda: True)
    fake = _install(monkeypatch)
    _reopen(customer_api, waiting)
    row = _row(waiting)
    assert fake.calls == [] and row["auto_draft_state"] == "skipped" and "daily AI cost limit reached" in row["auto_draft_reason"]


def test_no_key_or_automatic_ai_off_makes_no_call(waiting, customer_api, monkeypatch):
    """With the gate off nothing runs; the stale 'being sent automatically' line is cleared."""
    monkeypatch.setattr(config, "HAS_API_KEY", False)
    fake = _install(monkeypatch)
    _reopen(customer_api, waiting)
    row = _row(waiting)
    assert fake.calls == [] and row["auto_draft_state"] is None and row["auto_draft_reason"] is None


@pytest.mark.parametrize("note,original,expected", [
    ("", "anything", True), ("That did not help", "pair glasses", True), ("it doesn't work", "pair glasses", True),
    ("What are the zzquokka desk opening hours?", "Glasses will not pair They do not connect", False),
    ("My glasses do not connect", "Glasses will not pair. My glasses do not connect.", True),
    ("And how long does it take to charge?", "Battery life How long does the battery last?", False),
    ("That didn't help", "Battery life How long does the battery last?", True),
    ("How long does the battery last, really?", "Battery life How long does the battery last?", True),
    ("How long does the battery take to charge?", "Battery life How long does the battery last?", False),
    ("And how long does it take to charge?", "Battery life How long does the battery last on a full charge?", False),
    ("Does it work with an iPhone?", "Battery life How long does the battery last on a full charge?", False),
    ("That didn't help", "Battery life How long does the battery last on a full charge?", True),
    ("How long does the battery last, really?", "Battery life How long does the battery last on a full charge?", True)])
def test_repeats_recognises_empty_it_did_not_help_and_repeated_questions(note, original, expected):
    """The note check is plain code: empty, a short 'did not help', or mostly the original's words count as no new question."""
    assert reopen_flow.repeats(note, original) is expected


def test_the_ops_ticket_feed_names_the_person_who_sent_a_reply(waiting, api):
    """The ticket response carries the reviewer's display name for the conversation."""
    rid = db.execute("INSERT replies (ticket_id, draft, status, source, reviewer, decided_at) VALUES (?, 'Approved text', 'sent', 'ai_edited', 'zz_test_specialist', SYSUTCDATETIME())", (waiting,))
    r = next(x for x in api.get(f"/api/tickets/{waiting}").json()["replies"] if x["id"] == rid)
    assert r["reviewer_name"] and r["reviewer"] == "zz_test_specialist"
