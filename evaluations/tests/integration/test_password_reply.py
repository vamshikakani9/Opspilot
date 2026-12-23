"""BR-27 step A2: the automatic reply to a password reset request. A fixed message, no AI call, no email, same checks and hold as every auto-reply."""
import json

import pytest

from app import auto_reply, auto_send, config, db, password_reply
from helpers import FakeClient, message, text
from llm import client as llm_client

EMAIL = "zz_pwreply@example.com"
READY = {"created_via": "portal", "status": "triaged", "category": "account", "priority": "low", "sentiment": "neutral",
         "intent": "needs_action", "intent_confidence": 0.95, "action_intent": "password_reset", "is_english": 1, "injection_suspected": 0}


@pytest.fixture(autouse=True)
def _on(test_users):
    """Switches auto-reply on with the password reset switch at its default, and puts both back afterwards."""
    db.execute("UPDATE app_settings SET setting_value='1' WHERE setting_key='auto_reply_enabled'")
    db.execute("DELETE FROM app_settings WHERE setting_key='action_password_reset_enabled'")
    yield
    db.execute("UPDATE app_settings SET setting_value='0' WHERE setting_key='auto_reply_enabled'")
    db.execute("DELETE FROM app_settings WHERE setting_key='action_password_reset_enabled'")
    db.execute("DELETE FROM outbox WHERE kind <> 'reply'")


@pytest.fixture
def fake(monkeypatch):
    """A scripted client that fails the test if anything calls it, so 'no AI call' is proven."""
    client = FakeClient(message(text("must not be used"), stop_reason="end_turn"))
    monkeypatch.setattr(llm_client, "client", client)
    return client


def _ticket(make_ticket, test_users, body="I forgot my password. How do I reset it?", **over):
    """Creates a ticket for the test customer that passes every cheap check, with column overrides."""
    tid = make_ticket("Cannot sign in", body, EMAIL)
    cols = {**READY, "customer_user_id": test_users["customer"]["id"], **over}
    db.execute(f"UPDATE tickets SET {', '.join(f'{k}=?' for k in cols)} WHERE id=?", (*cols.values(), tid))
    return tid


def _row(tid):
    """Reads one ticket row."""
    return db.query("SELECT * FROM tickets WHERE id=?", (tid,))[0]


def test_a_password_reset_request_gets_a_fixed_reply_with_no_ai_call_and_no_email(make_ticket, test_users, fake):
    """Eligible: the stored text is the fixed message plus the footer; nothing was asked of the AI; no reset token or email exists."""
    tid = _ticket(make_ticket, test_users)
    auto_reply.consider(tid)
    row = _row(tid)
    assert row["auto_reply_state"] == "eligible" and fake.calls == []
    assert row["auto_reply_text"] == password_reply.text() and "Forgot password?" in row["auto_reply_text"] and "30 minutes" in row["auto_reply_text"]
    assert row["auto_reply_text"].endswith(config.AUTO_REPLY_FOOTER)
    assert json.loads(row["auto_reply_sources"]) == [] and row["auto_reply_prompt"] == "fixed:password_reset_reply" and row["auto_reply_model"] is None
    texts = {c["key"]: c["text"] for c in json.loads(row["auto_reply_checks"])}
    assert texts["intent"] == "Read as a password reset request" and "fixed message" in texts["reply"] and "category is allowed" in texts["category"]
    assert db.query("SELECT COUNT(*) AS n FROM password_resets WHERE user_id=?", (test_users["customer"]["id"],))[0]["n"] == 0
    assert db.query("SELECT COUNT(*) AS n FROM outbox WHERE kind <> 'reply'")[0]["n"] == 0
    assert db.query("SELECT COUNT(*) AS n FROM audit_log WHERE ticket_id=? AND action='auto_reply_eligible'", (tid,))[0]["n"] == 1


def test_the_fixed_wording_passes_the_same_reply_checks_as_an_ai_reply():
    """No promise, time frame, date, placeholder or blocked topic in the message: the AI-reply checker accepts it."""
    assert auto_reply._reply_problem(password_reply.REPLY.format(minutes=config.RESET_TOKEN_MINUTES), [], "") is None


@pytest.mark.parametrize("body", ["I forgot my password", "Please reset my password", "I want to change my password"])
def test_the_ordinary_recovery_phrases_are_allowed(body, make_ticket, test_users, fake):
    """The blocked-topic list lets exactly these three through for this intent."""
    tid = _ticket(make_ticket, test_users, body)
    auto_reply.consider(tid)
    assert _row(tid)["auto_reply_state"] == "eligible"


@pytest.mark.parametrize("body,phrase", [("My account was hacked, reset my password", "hacked"), ("I am locked out of my account", "locked out"),
                                         ("Reset my password and change my email", "change my email"), ("I forgot my password, also a refund please", "refund")])
def test_other_blocked_topics_still_send_it_to_a_person(body, phrase, make_ticket, test_users, fake):
    """Security incidents, email changes and money words are not part of the allowed phrases."""
    tid = _ticket(make_ticket, test_users, body)
    auto_reply.consider(tid)
    row = _row(tid)
    assert row["auto_reply_state"] == "blocked" and phrase in row["auto_reply_reason"] and fake.calls == []
    assert db.query("SELECT COUNT(*) AS n FROM replies WHERE ticket_id=?", (tid,))[0]["n"] == 0


@pytest.mark.parametrize("over,words", [
    ({"sentiment": "negative"}, "customer sounds upset"), ({"priority": "high"}, "high priority"), ({"priority": "urgent"}, "urgent priority"),
    ({"intent_confidence": 0.5}, "not sure enough it is a password reset request"), ({"is_english": 0}, "not in English"),
    ({"injection_suspected": 1}, "trying to instruct the AI"), ({"created_via": "ops"}, "not raised by the customer")],
    ids=["angry", "high", "urgent", "low confidence", "not English", "injection", "not portal"])
def test_every_existing_check_still_applies(over, words, make_ticket, test_users, fake):
    """An angry, urgent, unsure, non-English, suspicious or non-portal ticket goes to a person."""
    tid = _ticket(make_ticket, test_users, **over)
    auto_reply.consider(tid)
    row = _row(tid)
    assert row["auto_reply_state"] == "blocked" and words in row["auto_reply_reason"] and fake.calls == []


def test_with_the_switch_off_the_ticket_goes_to_a_person_and_says_why(make_ticket, test_users, fake, lead_api):
    """The lead's switch controls this reply; the reason names it."""
    lead_api.put("/api/settings/actions/password_reset", json={"enabled": False})
    tid = _ticket(make_ticket, test_users)
    auto_reply.consider(tid)
    assert _row(tid)["auto_reply_state"] == "blocked" and "password reset reply is switched off" in _row(tid)["auto_reply_reason"]


def test_a_reopened_ticket_is_never_decided_again(make_ticket, test_users, fake):
    """The reopened state is final."""
    tid = _ticket(make_ticket, test_users, auto_reply_state="reopened")
    auto_reply.consider(tid)
    assert _row(tid)["auto_reply_state"] == "reopened" and fake.calls == []


def test_the_reply_is_held_sent_after_the_hold_and_the_ticket_waits_for_the_customer(make_ticket, test_users, fake):
    """Same flow as every auto-reply: held, then sent by the fixed job into the reply outbox, ticket waits for the customer."""
    tid = _ticket(make_ticket, test_users)
    auto_reply.consider(tid)
    rid = auto_send.hold(tid)
    assert rid and _row(tid)["auto_reply_state"] == "held"
    db.execute("UPDATE replies SET send_after = DATEADD(MINUTE, -1, SYSUTCDATETIME()) WHERE id=?", (rid,))
    auto_send.send_due()
    t = _row(tid)
    assert t["status"] == "waiting_customer" and t["auto_reply_state"] == "sent"
    ob = db.query("SELECT kind, reply_id, body FROM outbox WHERE ticket_id=?", (tid,))
    assert len(ob) == 1 and ob[0]["kind"] == "reply" and ob[0]["reply_id"] == rid and "Forgot password?" in ob[0]["body"]
