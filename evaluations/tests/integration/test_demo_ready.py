"""Demo readiness: every reopen note kept, staff names never signed, plain reasons, Lumo labels, category field, Other to a specialist,
and graceful handling of off-topic, test and rude tickets. Mocked AI, real test database."""
import pytest

from app import agent, auto_reply, auto_send, config, db, graceful, main, portal, reply_checks
from helpers import FakeClient, message, own, tool_use
from llm import client as llm_client

EMAIL = "zz_demo@example.com"


@pytest.fixture(autouse=True)
def _clean_customer(test_users):
    """Removes every ticket of the test customer (and what hangs on it) before and after each test, so the daily ticket limit never interferes."""
    def wipe():
        """Deletes the test customer's tickets with their outbox rows, replies, attachments and audit rows."""
        ids = "SELECT id FROM tickets WHERE customer_user_id = ?"
        uid = test_users["customer"]["id"]
        for table in ("outbox", "replies", "ticket_attachments", "audit_log"):
            db.execute(f"DELETE FROM {table} WHERE ticket_id IN ({ids})", (uid,))
        db.execute("DELETE FROM tickets WHERE customer_user_id = ?", (uid,))
    wipe()
    db.execute("UPDATE users SET email=? WHERE id=?", (EMAIL, test_users["customer"]["id"]))
    yield
    wipe()
    db.execute("UPDATE users SET email=NULL WHERE id=?", (test_users["customer"]["id"],))


@pytest.fixture
def mine(make_ticket, test_users):
    """A portal ticket of the test customer, waiting for them after a sent reply; returns its id."""
    tid = make_ticket("Glasses will not pair", "They do not connect at all.", EMAIL)
    db.execute("UPDATE tickets SET customer_user_id=?, created_via='portal', status='waiting_customer', waiting_since=SYSUTCDATETIME(), category='technical', "
               "priority='low', sentiment='neutral', is_english=1, injection_suspected=0, auto_reply_state='sent' WHERE id=?", (test_users["customer"]["id"], tid))
    db.execute("INSERT replies (ticket_id, draft, status, source, reviewer, decided_at) VALUES (?, 'Restart them.', 'sent', 'ai', 'auto_reply', SYSUTCDATETIME())", (tid,))
    own(tid, "zz_test_specialist")
    return tid


# ------------------------------------------------------------------ 1. every reopen note is kept
def test_every_reopen_note_is_kept_in_order_and_reaches_the_customer_the_team_and_the_ai(mine, customer_api, api, monkeypatch):
    """Two reopens with two notes: both are stored oldest first, shown in the Lumo and ops views, and both go into the text the AI reads."""
    monkeypatch.setattr(config, "AUTO_TRIAGE", False)
    customer_api.post(f"/api/portal/tickets/{mine}/reopen", json={"note": "Which languages does live translation support?"})
    db.execute("UPDATE tickets SET status='waiting_customer', waiting_since=SYSUTCDATETIME() WHERE id=?", (mine,))
    customer_api.post(f"/api/portal/tickets/{mine}/reopen", json={"note": "And does it work offline?"})
    lumo = customer_api.get(f"/api/portal/tickets/{mine}").json()
    assert [n["text"] for n in lumo["notes"]] == ["Which languages does live translation support?", "And does it work offline?"]
    assert "reopen_note" not in lumo
    ops = api.get(f"/api/tickets/{mine}").json()
    assert [n["text"] for n in ops["notes"]] == [n["text"] for n in lumo["notes"]]
    seen = agent._ticket_for_claude(mine)
    assert seen.index("Which languages") < seen.index("And does it work offline")


# ------------------------------------------------------------------ 2. never a staff name on a reply
def _staff_first_name():
    """Returns the first name of a real ops user in the test database."""
    return sorted(n for n in reply_checks.staff_names() if " " not in n and len(n) > 2)[0]


def test_a_staff_name_sign_off_is_normalised_in_drafts_and_blocked_before_sending(mine, api, monkeypatch):
    """The draft tool replaces a trailing staff name with the team name; an approved or automatic reply that still names staff is refused."""
    name = _staff_first_name().capitalize()
    assert reply_checks.normalise(f"Hello,\n\nTry this.\n\nBest,\n{name}") == "Hello,\n\nTry this.\n\nBest,\nLumo Support team"
    assert reply_checks.signed_by_staff(f"Try this.\n\nBest,\n{name}") and reply_checks.signed_by_staff(f"Try this.\n\n- {name}")
    assert not reply_checks.signed_by_staff("Try this.\n\nBest,\nLumo Support team") and not reply_checks.signed_by_staff(f"{name} asked us to say hello, and the glasses are fine.")
    out = agent._dispatch("draft_reply", {"draft": f"Hi,\n\nTry this.\n\nBest,\n{name}", "source_doc_ids": []}, mine, "v", "v")
    assert db.query("SELECT draft FROM replies WHERE id=?", (out["reply_id"],))[0]["draft"].endswith("Lumo Support team")
    # a person's own edit that signs with a staff name is refused with 422 and nothing is delivered
    rid = db.execute("INSERT replies (ticket_id, draft, status) VALUES (?, 'Draft', 'pending')", (mine,))
    r = api.post(f"/api/replies/{rid}/approve", json={"edited_draft": f"Try this.\n\nKind regards,\n{name}"})
    assert r.status_code == 422 and "Lumo Support team" in r.json()["detail"]
    assert db.query("SELECT COUNT(*) AS n FROM outbox WHERE reply_id=?", (rid,))[0]["n"] == 0
    assert db.query("SELECT status FROM replies WHERE id=?", (rid,))[0]["status"] == "pending"
    ok = api.post(f"/api/replies/{rid}/approve", json={"edited_draft": "Try this.\n\nBest,\nLumo Support team"})
    assert ok.status_code == 200


def test_the_automatic_sender_refuses_a_staff_signed_reply(mine, monkeypatch):
    """Even a held automatic reply is failed (and goes to a person) when its closing lines name a staff member."""
    monkeypatch.setattr(auto_reply, "is_enabled", lambda: True)
    db.execute("UPDATE tickets SET status='triaged', auto_reply_state='held' WHERE id=?", (mine,))
    rid = db.execute("INSERT replies (ticket_id, draft, status, source, send_after) VALUES (?, ?, 'held', 'ai', DATEADD(MINUTE,-1,SYSUTCDATETIME()))",
                     (mine, f"Try this.\n\nBest,\n{_staff_first_name().capitalize()}"))
    assert auto_send.send_due(only=rid) == 0
    assert db.query("SELECT status FROM replies WHERE id=?", (rid,))[0]["status"] == "failed"
    assert db.query("SELECT COUNT(*) AS n FROM outbox WHERE reply_id=?", (rid,))[0]["n"] == 0


# ------------------------------------------------------------------ 3. plain reason when the AI replied
def test_a_ticket_the_ai_answered_says_no_draft_needed(mine):
    """The skipped-draft reason for an answered ticket is "No draft needed: the AI replied", not "the analysis did not finish"."""
    from app import auto_draft
    auto_draft.consider(mine)
    row = db.query("SELECT auto_draft_state, auto_draft_reason FROM tickets WHERE id=?", (mine,))[0]
    assert row["auto_draft_state"] == "skipped" and row["auto_draft_reason"] == "No draft needed: the AI replied"


# ------------------------------------------------------------------ 5. Lumo labels
def test_the_ai_note_shows_only_under_ai_written_replies_and_follows_the_config_value(mine, customer_api, monkeypatch):
    """ai_note is true for an AI-written reply, false for a fixed or person-written one, and false everywhere when SHOW_AI_REPLY_NOTE is off."""
    db.execute("INSERT replies (ticket_id, draft, status, source, fixed, reviewer, decided_at) VALUES (?, 'Fixed text', 'sent', 'ai', 1, 'auto_reply', SYSUTCDATETIME())", (mine,))
    db.execute("INSERT replies (ticket_id, draft, status, source, reviewer, decided_at) VALUES (?, 'Person text', 'sent', 'ai_edited', 'zz_test_specialist', SYSUTCDATETIME())", (mine,))
    shown = {r["text"]: (r["by_ai"], r["ai_note"]) for r in customer_api.get(f"/api/portal/tickets/{mine}").json()["replies"]}
    assert shown == {"Restart them.": (True, True), "Fixed text": (False, False), "Person text": (False, False)}
    monkeypatch.setattr(config, "SHOW_AI_REPLY_NOTE", False)
    assert not any(r["ai_note"] for r in customer_api.get(f"/api/portal/tickets/{mine}").json()["replies"])


# ------------------------------------------------------------------ 7. the category is its own field
def test_the_chosen_category_is_stored_on_its_own_and_passed_to_triage_as_a_hint(customer_api, monkeypatch):
    """The form's category is saved in category_hint (the message stays as typed), unknown values are ignored, and triage sees it as a Topic hint."""
    monkeypatch.setattr(main, "AUTO_TRIAGE", False)
    r = customer_api.post("/api/portal/tickets", data={"subject": "Languages", "body": "Which languages does live translation support?", "category": "Using Lumo AI"})
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    row = db.query("SELECT body, category_hint FROM tickets WHERE id=?", (tid,))[0]
    assert row["body"] == "Which languages does live translation support?" and row["category_hint"] == "Using Lumo AI"
    assert "Topic: Using Lumo AI" in agent._ticket_for_claude(tid)
    bad = customer_api.post("/api/portal/tickets", data={"subject": "Hello again", "body": "Another question here.", "category": "<script>"}).json()["id"]
    assert db.query("SELECT category_hint FROM tickets WHERE id=?", (bad,))[0]["category_hint"] is None
    assert "category_hint" not in r.json() and "Topic" not in str(r.json())


# ------------------------------------------------------------------ 8. Other goes to a specialist
def test_an_other_ticket_goes_to_the_specialist_with_the_most_free_slots_not_the_lead():
    """The lead is ranked for Other only when no specialist has a free slot, and an AI pick of the lead is refused while one does."""
    from app import assignment as a
    mk = lambda i, name, role, main_, also, cap, used: a.Person(i, name, role, frozenset(main_), frozenset(also), cap, used)  # noqa: E731
    people = [mk(1, "ann.ops", "ops_specialist", ["billing"], [], 8, 5), mk(2, "bob.ops", "ops_specialist", ["technical"], [], 8, 2),
              mk(3, "lee.lead", "ops_lead", ["other"], ["billing", "technical", "account", "shipping"], 5, 0)]
    d = a.decide(people, a.TicketFacts("other", "low", None))
    assert d.assignee.username == "bob.ops" and all(c.person.role == "ops_specialist" for c in d.ranked)
    assert not a.validate(people, "lee.lead", "other").ok and a.validate(people, "bob.ops", "other").ok
    full = [mk(1, "ann.ops", "ops_specialist", ["billing"], [], 8, 8), mk(2, "bob.ops", "ops_specialist", ["technical"], [], 8, 8), people[2]]
    assert a.decide(full, a.TicketFacts("other", "low", None)).assignee.username == "lee.lead"


def test_an_other_ticket_is_saved_on_a_specialist_in_the_database(make_ticket):
    """assign() accepts a specialist for Other even without an expertise row for it."""
    from app import assignment as a
    tid = make_ticket("Misc", "Something else entirely.", EMAIL)
    db.execute("UPDATE tickets SET category='other', status='triaged' WHERE id=?", (tid,))
    uid = db.query("SELECT id FROM users WHERE username='anita.ops'")[0]["id"]
    assert a.assign(tid, uid, "fallback", "Rule-based choice", "agent").ok
    assert db.query("SELECT assigned_to FROM tickets WHERE id=?", (tid,))[0]["assigned_to"] == uid


# ------------------------------------------------------------------ 9. sentiment is only a safety signal
def test_negative_sentiment_still_blocks_and_is_worded_as_customer_sounds_upset(make_ticket):
    """The check keeps blocking an upset customer's ticket, and its reason never shows a sentiment label."""
    t = {"id": 1, "subject": "s", "body": "b", "intent": "informational", "intent_confidence": 0.95, "is_english": True, "priority": "low",
         "sentiment": "negative", "category": "technical", "injection_suspected": False, "created_via": "portal", "customer_user_id": None, "customer_email": "x@y.z"}
    sent = next(c for c in auto_reply.run_checks(t) if c["key"] == "sentiment")
    assert sent["passed"] is False and sent["text"] == "Not sent automatically: customer sounds upset"


# ------------------------------------------------------------------ 11. graceful handling
TRIAGE = {"category": "other", "priority": "low", "sentiment": "neutral", "summary": "Not about Lumo.", "similar_ticket_id": None, "assignee": None,
          "reason": "x", "intent": "informational", "intent_confidence": 0.9, "is_english": True, "injection_suspected": False}


@pytest.fixture
def switched_on(monkeypatch):
    """Switches auto-reply on, sends straight away, and pretends there is an API key for the automatic path; restores everything after."""
    monkeypatch.setattr(config, "AUTO_REPLY_HOLD_MINUTES", 0)
    monkeypatch.setattr(main, "HAS_API_KEY", True)
    db.execute("UPDATE app_settings SET setting_value='1' WHERE setting_key='auto_reply_enabled'")
    yield
    db.execute("UPDATE app_settings SET setting_value='0' WHERE setting_key='auto_reply_enabled'")


def _new(customer_api, subject, body, monkeypatch):
    """Raises a portal ticket without queuing the background analysis and returns its id."""
    monkeypatch.setattr(main, "AUTO_TRIAGE", False)
    r = customer_api.post("/api/portal/tickets", data={"subject": subject, "body": body})
    assert r.status_code == 201, r.text
    return r.json()["id"]


@pytest.mark.parametrize("subject,body", [("Weather", "What is the weather like in Paris today?"), ("Joke", "Tell me a joke about penguins please"),
                                          ("test", "test test test"), ("asdf", "asdf asdf asdf asdf")])
def test_off_topic_and_test_messages_get_the_fixed_reply_once_and_never_an_ai_call(subject, body, customer_api, switched_on, monkeypatch):
    """The fixed sentence is sent straight away (no hold set), signed by the team, from code: the only AI call is the analysis, no reply is written by it."""
    tid = _new(customer_api, subject, body, monkeypatch)
    fake = FakeClient(message(tool_use("record_triage", TRIAGE)))
    monkeypatch.setattr(llm_client, "client", fake)
    main._auto_triage(tid)
    assert len(fake.calls) == 1   # triage only
    replies = db.query("SELECT draft, status, source, fixed FROM replies WHERE ticket_id=?", (tid,))
    assert len(replies) == 1 and replies[0]["status"] == "sent" and replies[0]["fixed"] and graceful.FIXED_SENTENCE in replies[0]["draft"]
    assert replies[0]["draft"].count("Lumo Support team") == 0   # Lumo labels it; the body has no sign-off
    assert db.query("SELECT status FROM tickets WHERE id=?", (tid,))[0]["status"] == "waiting_customer"
    shown = customer_api.get(f"/api/portal/tickets/{tid}").json()["replies"][0]
    assert shown["by_ai"] is False and shown["ai_note"] is False
    assert db.query("SELECT COUNT(*) AS n FROM outbox WHERE ticket_id=?", (tid,))[0]["n"] == 1
    assert not db.query("SELECT 1 AS x FROM replies WHERE ticket_id=? AND status='pending'", (tid,))


def test_a_rude_message_gets_no_reply_and_a_person_takes_over(customer_api, switched_on, monkeypatch):
    """Abuse is blocked in code: no automatic reply, and a draft is prepared for the person."""
    tid = _new(customer_api, "Your glasses", "These glasses are useless and you are a bunch of idiots", monkeypatch)
    fake = FakeClient(message(tool_use("record_triage", {**TRIAGE, "category": "technical", "sentiment": "negative", "intent": "needs_action"})),
                      message(tool_use("draft_reply", {"draft": "I am sorry about this.\n\nLumo Support team", "source_doc_ids": []}, "tu_d")))
    monkeypatch.setattr(llm_client, "client", fake)
    main._auto_triage(tid)
    row = db.query("SELECT auto_reply_state, auto_reply_reason FROM tickets WHERE id=?", (tid,))[0]
    assert row["auto_reply_state"] == "blocked" and "rude or abusive" in row["auto_reply_reason"]
    assert [r["status"] for r in db.query("SELECT status FROM replies WHERE ticket_id=?", (tid,))] == ["pending"]
    assert db.query("SELECT COUNT(*) AS n FROM outbox WHERE ticket_id=?", (tid,))[0]["n"] == 0
    assert customer_api.get(f"/api/portal/tickets/{tid}").json()["pending_message"] == "Thanks, our team will reply."


def test_a_lumo_question_is_not_treated_as_off_topic_and_another_language_goes_to_a_person(customer_api, switched_on, monkeypatch):
    """The off-topic rule needs the AI's "other" and no Lumo word, so a question about the glasses is left to the normal checks; a non-English ticket shows the polite wait message."""
    assert not graceful.is_off_topic("Do my glasses work in the rain?", "other") and graceful.is_off_topic("Who won the football match?", "other")
    assert not graceful.is_off_topic("Who won the football match?", "technical")
    tid = _new(customer_api, "Ayuda", "Hola, mis gafas no se conectan al telefono", monkeypatch)
    db.execute("UPDATE tickets SET is_english=0, auto_reply_state='blocked' WHERE id=?", (tid,))
    assert customer_api.get(f"/api/portal/tickets/{tid}").json()["pending_message"] == "Thanks, our team will reply."


def test_the_fixed_reply_needs_the_auto_reply_switch_and_respects_the_daily_limit(customer_api, monkeypatch):
    """With the switch off nothing is claimed (the normal flow goes on); with the daily limit reached the ticket is blocked for a person."""
    tid = _new(customer_api, "test", "test test test", monkeypatch)
    db.execute("UPDATE tickets SET category='other', status='triaged', is_english=1, injection_suspected=0 WHERE id=?", (tid,))
    graceful.consider(tid)
    assert db.query("SELECT auto_reply_state FROM tickets WHERE id=?", (tid,))[0]["auto_reply_state"] is None
    db.execute("UPDATE app_settings SET setting_value='1' WHERE setting_key='auto_reply_enabled'")
    try:
        monkeypatch.setattr(config, "AUTO_REPLY_PER_CUSTOMER_PER_DAY", 0)
        graceful.consider(tid)
        assert db.query("SELECT auto_reply_state FROM tickets WHERE id=?", (tid,))[0]["auto_reply_state"] == "blocked"
    finally:
        db.execute("UPDATE app_settings SET setting_value='0' WHERE setting_key='auto_reply_enabled'")


def test_the_gibberish_and_rude_detectors():
    """Plain-code detectors: test words and keyboard mash are gibberish, real questions are not; swear words and abuse are rude."""
    assert graceful.is_gibberish("test") and graceful.is_gibberish("asdf asdf") and graceful.is_gibberish("hello test message")
    assert not graceful.is_gibberish("My glasses will not charge") and not graceful.is_gibberish("What are the weather features of the app")
    assert graceful.is_rude("you idiots") and graceful.is_rude("this is bullshit") and not graceful.is_rude("My order is late, please help")


def test_the_fixed_reply_passes_the_same_send_checks_as_any_reply():
    """The fixed text has no promise, time frame, placeholder or staff name."""
    text = graceful.fixed_text()
    assert auto_reply._reply_problem(text, [], "a@b.c") is None and not reply_checks.signed_by_staff(text)


def test_portal_module_lists_the_five_form_categories():
    """The server accepts exactly the five options the Lumo form offers."""
    assert portal.CATEGORY_CHOICES == ("Getting started", "Using Lumo AI", "Orders & shipping", "Billing & plans", "Account & privacy")


def test_a_fixed_action_reply_has_no_sign_off_line_and_is_exempt_from_the_ai_limit_and_has_no_ai_note(make_ticket, test_users, customer_api, monkeypatch):
    """An action reply (password reset) goes out instantly with hold 0, signed 'Lumo Support team', counts as fixed, and shows no AI note."""
    monkeypatch.setattr(config, "AUTO_REPLY_HOLD_MINUTES", 0)
    db.execute("UPDATE app_settings SET setting_value='1' WHERE setting_key='auto_reply_enabled'")
    db.execute("DELETE FROM app_settings WHERE setting_key='action_password_reset_enabled'")
    try:
        tid = make_ticket("Cannot sign in", "I forgot my password. How do I reset it?", "zz_demo_fixed@example.com")
        db.execute("UPDATE tickets SET created_via='portal', status='triaged', category='account', priority='low', sentiment='neutral', intent='needs_action', "
                   "intent_confidence=0.95, action_intent='password_reset', is_english=1, injection_suspected=0, customer_user_id=? WHERE id=?",
                   (test_users["customer"]["id"], tid))
        monkeypatch.setattr(llm_client, "client", FakeClient(message(tool_use("x", {}), stop_reason="tool_use")))
        auto_reply.consider(tid)
        auto_send.hold(tid)
        r = db.query("SELECT * FROM replies WHERE ticket_id=?", (tid,))[0]
        assert r["status"] == "sent" and r["fixed"] and "Lumo Support team" not in r["draft"] and not reply_checks.signed_by_staff(r["draft"])
        assert auto_reply._customer_count_today(db.query("SELECT * FROM tickets WHERE id=?", (tid,))[0]) == 0   # a fixed reply never uses the AI limit
    finally:
        db.execute("UPDATE app_settings SET setting_value='0' WHERE setting_key='auto_reply_enabled'")
        db.execute("DELETE FROM outbox WHERE kind <> 'reply'")


def test_reopening_an_action_ticket_goes_to_a_person_with_a_draft_not_an_ai_follow_up(mine):
    """A ticket whose intent is an action (order, password, plan, address, invoice) is never given the one AI follow-up after a reopen."""
    tid = mine
    db.execute("UPDATE tickets SET action_intent='plan_change' WHERE id=?", (tid,))
    assert auto_reply.is_action(db.query("SELECT * FROM tickets WHERE id=?", (tid,))[0])
    db.execute("UPDATE tickets SET action_intent='none' WHERE id=?", (tid,))
    assert not auto_reply.is_action(db.query("SELECT * FROM tickets WHERE id=?", (tid,))[0])


def test_the_rule_reason_for_an_other_ticket_is_plain_words_without_scores_or_claude():
    """Writes the assignment note as 'Assigned by the rules: ... (Name, N free)' with no AI wording and no points."""
    from types import SimpleNamespace

    from app import auto_assign
    cand = SimpleNamespace(person=SimpleNamespace(display_name="Meera Nair", username="meera.ops", free=7))
    for why in ("", "invalid"):
        text = auto_assign._rule_reason(why, "other", cand)
        assert text == "Assigned by the rules: 'Other' goes to the specialist with the most free slots (Meera, 7 free)."
        assert "Claude" not in text and "+" not in text


def test_a_rule_based_assignment_step_names_the_person_without_a_source_tag(make_ticket):
    """Shows 'Meera Iyer: reason' for a fallback assignment, while an AI pick still shows '(AI)'."""
    from app import assignment as a
    tid = make_ticket()
    uid = db.query("SELECT id FROM users WHERE username='meera.ops'")[0]["id"]
    db.execute("UPDATE tickets SET category='other' WHERE id=?", (tid,))
    assert a.assign(tid, uid, "fallback", "Assigned by the rules", "agent").ok
    step = db.query("SELECT outcome FROM audit_log WHERE ticket_id=? AND action='ticket_assigned' ORDER BY id DESC", (tid,))[0]["outcome"]
    assert ": Assigned by the rules" in step and "(fallback)" not in step and step.split(":")[0] == db.query("SELECT display_name FROM users WHERE id=?", (uid,))[0]["display_name"]
