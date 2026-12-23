"""BR-27 step A3: the automatic reply to a request to pause or cancel AI Pro. A fixed message, no AI call, an offer only the customer can act on."""
import json

import pytest

from app import auto_reply, auto_send, config, db, plan_reply
from helpers import FakeClient, message, text
from llm import client as llm_client

READY = {"created_via": "portal", "status": "triaged", "category": "billing", "priority": "low", "sentiment": "neutral",
         "intent": "needs_action", "intent_confidence": 0.95, "action_intent": "plan_change", "is_english": 1, "injection_suspected": 0}


@pytest.fixture(autouse=True)
def _on(test_users):
    """Switches auto-reply on with the plan switch at its default and puts everything back afterwards."""
    a = test_users["customer"]["id"]
    db.execute("UPDATE app_settings SET setting_value='1' WHERE setting_key='auto_reply_enabled'")
    db.execute("DELETE FROM app_settings WHERE setting_key='action_plan_change_enabled'")
    db.execute("DELETE FROM subscriptions WHERE customer_id=?", (a,))
    yield
    db.execute("UPDATE app_settings SET setting_value='0' WHERE setting_key='auto_reply_enabled'")
    db.execute("DELETE FROM app_settings WHERE setting_key='action_plan_change_enabled'")
    db.execute("DELETE FROM pending_actions WHERE customer_id=?", (a,))
    db.execute("DELETE FROM subscriptions WHERE customer_id=?", (a,))
    db.execute("DELETE FROM outbox WHERE kind <> 'reply'")


@pytest.fixture
def fake(monkeypatch):
    """A scripted client that is never expected to be called, so 'no AI call' is proven."""
    client = FakeClient(message(text("must not be used"), stop_reason="end_turn"))
    monkeypatch.setattr(llm_client, "client", client)
    return client


def _plan(test_users, status="active", code="ai_pro_monthly"):
    """Gives the test customer a plan and returns its id."""
    return db.execute("INSERT subscriptions (customer_id, plan_code, status, renews_at) VALUES (?,?,?, '2027-02-01')", (test_users["customer"]["id"], code, status))


def _ticket(make_ticket, test_users, body="Can I pause my AI Pro plan for a month?", **over):
    """Creates a ticket for the test customer that passes every cheap check, with column overrides."""
    tid = make_ticket("About my plan", body, "zz_planreply@example.com")
    cols = {**READY, "customer_user_id": test_users["customer"]["id"], **over}
    db.execute(f"UPDATE tickets SET {', '.join(f'{k}=?' for k in cols)} WHERE id=?", (*cols.values(), tid))
    return tid


def _row(tid):
    """Reads one ticket row."""
    return db.query("SELECT * FROM tickets WHERE id=?", (tid,))[0]


def _offers(tid):
    """Lists the offers recorded for a ticket."""
    return db.query("SELECT * FROM pending_actions WHERE ticket_id=?", (tid,))


def test_a_plan_request_gets_a_fixed_reply_and_one_offer_nothing_is_changed(make_ticket, test_users, fake):
    """Eligible with no AI call: the text names the plan and date and says to confirm on Lumo; one 'proposed' offer exists; the plan is untouched."""
    sid = _plan(test_users)
    tid = _ticket(make_ticket, test_users)
    auto_reply.consider(tid)
    row = _row(tid)
    assert row["auto_reply_state"] == "eligible" and fake.calls == []
    assert row["auto_reply_text"] == plan_reply.text({"plan_code": "ai_pro_monthly", "renews_at": db.query("SELECT renews_at FROM subscriptions WHERE id=?", (sid,))[0]["renews_at"]})
    assert "Lumo AI Pro, monthly" in row["auto_reply_text"] and "1 February 2027" in row["auto_reply_text"] and "nothing changes until you confirm" in row["auto_reply_text"]
    assert row["auto_reply_text"].endswith(config.AUTO_REPLY_FOOTER) and row["auto_reply_prompt"] == "fixed:plan_change_reply" and row["auto_reply_model"] is None
    (offer,) = _offers(tid)
    assert offer["status"] == "proposed" and offer["kind"] == "pause_plan" and json.loads(offer["params"]) == {"subscription_id": sid, "highlight": "pause"}
    assert db.query("SELECT status FROM subscriptions WHERE id=?", (sid,))[0]["status"] == "active"
    texts = {c["key"]: c["text"] for c in json.loads(row["auto_reply_checks"])}
    assert texts["plan"] == "Plan looked up: Lumo AI Pro, monthly · active" and texts["intent"] == "Read as a plan change request" and "fixed message" in texts["reply"]
    audits = [r["action"] for r in db.query("SELECT action FROM audit_log WHERE ticket_id=? ORDER BY id", (tid,))]
    assert "plan_lookup" in audits and "plan_action_proposed" in audits and "auto_reply_eligible" in audits


def test_the_fixed_wording_passes_the_ai_reply_checks_apart_from_its_own_date():
    """No promise, time frame, placeholder or blocked topic: the same checker accepts it once the stored date is taken out."""
    from datetime import date
    body = plan_reply.text({"plan_code": "ai_pro_yearly", "renews_at": date(2027, 2, 1)})
    assert "1 February 2027" in body
    assert auto_reply._reply_problem(body.replace("1 February 2027", ""), [], "") is None


@pytest.mark.parametrize("body,mark", [("Please cancel my AI Pro", "cancel"), ("Can I pause it?", "pause"), ("Cancel or pause, not sure", None), ("About my plan", None)])
def test_the_offer_remembers_which_button_to_highlight(body, mark, make_ticket, test_users, fake):
    """Highlight from the words; the kind follows it but the customer still picks."""
    _plan(test_users)
    tid = _ticket(make_ticket, test_users, body)
    auto_reply.consider(tid)
    (offer,) = _offers(tid)
    assert json.loads(offer["params"])["highlight"] == mark and offer["kind"] == ("cancel_plan" if mark == "cancel" else "pause_plan")


@pytest.mark.parametrize("status,words", [("paused", "already paused"), ("cancelling", "already set to end"), ("cancelled", "already cancelled")])
def test_a_plan_that_is_not_active_goes_to_a_person(status, words, make_ticket, test_users, fake):
    """No offer is made."""
    _plan(test_users, status)
    tid = _ticket(make_ticket, test_users)
    auto_reply.consider(tid)
    assert _row(tid)["auto_reply_state"] == "blocked" and words in _row(tid)["auto_reply_reason"] and _offers(tid) == [] and fake.calls == []


def test_no_plan_two_active_plans_or_no_account_go_to_a_person(make_ticket, test_users, fake):
    """Each case is blocked with its own reason and no offer."""
    tid = _ticket(make_ticket, test_users)
    auto_reply.consider(tid)
    assert "has no AI Pro plan" in _row(tid)["auto_reply_reason"]
    _plan(test_users)
    _plan(test_users, code="ai_pro_yearly")
    tid2 = _ticket(make_ticket, test_users)
    auto_reply.consider(tid2)
    assert "more than one active plan" in _row(tid2)["auto_reply_reason"]
    tid3 = _ticket(make_ticket, test_users, customer_user_id=None)
    auto_reply.consider(tid3)
    assert "not linked to a customer account" in _row(tid3)["auto_reply_reason"]
    assert _offers(tid) == _offers(tid2) == _offers(tid3) == []


def test_another_customers_plan_is_never_read(make_ticket, test_users, fake):
    """A plan exists only for someone else: this ticket finds none."""
    from app.auth import hash_password
    db.execute("DELETE FROM users WHERE username='zz_plan_other'")
    other = db.execute("INSERT users (username, display_name, password_hash, role) VALUES ('zz_plan_other','O',?,'customer')", (hash_password("longenough1"),))
    db.execute("INSERT subscriptions (customer_id, plan_code, status) VALUES (?, 'ai_pro_monthly', 'active')", (other,))
    try:
        tid = _ticket(make_ticket, test_users)
        auto_reply.consider(tid)
        assert "has no AI Pro plan" in _row(tid)["auto_reply_reason"]
    finally:
        db.execute("DELETE FROM users WHERE id=?", (other,))


def test_cancel_my_subscription_is_allowed_for_this_intent_but_account_deletion_and_money_words_are_not(make_ticket, test_users, fake):
    """Only 'cancel my subscription' is let through; everything else on the blocked list still goes to a person."""
    _plan(test_users)
    ok = _ticket(make_ticket, test_users, "Please cancel my subscription")
    auto_reply.consider(ok)
    assert _row(ok)["auto_reply_state"] == "eligible"
    for body, phrase in (("Cancel my account please", "cancel my account"), ("Please delete my account", "delete my account"),
                         ("Cancel my AI Pro and give me a refund", "refund"), ("Pause my plan, I was charged twice", "charged twice")):
        tid = _ticket(make_ticket, test_users, body)
        auto_reply.consider(tid)
        assert _row(tid)["auto_reply_state"] == "blocked" and phrase in _row(tid)["auto_reply_reason"]
    assert len(db.query("SELECT 1 AS x FROM pending_actions WHERE customer_id=?", (test_users["customer"]["id"],))) == 1


@pytest.mark.parametrize("over,words", [
    ({"sentiment": "negative"}, "customer sounds upset"), ({"priority": "high"}, "high priority"), ({"intent_confidence": 0.5}, "not sure enough it is a plan change request"),
    ({"is_english": 0}, "not in English"), ({"injection_suspected": 1}, "trying to instruct the AI"), ({"created_via": "ops"}, "not raised by the customer"),
    ({"auto_reply_state": "reopened"}, None)], ids=["angry", "high", "low confidence", "not English", "injection", "not portal", "reopened"])
def test_every_existing_check_still_applies(over, words, make_ticket, test_users, fake):
    """Angry, urgent, unsure, non-English, suspicious, non-portal and reopened tickets never get an offer."""
    _plan(test_users)
    tid = _ticket(make_ticket, test_users, **over)
    auto_reply.consider(tid)
    row = _row(tid)
    assert _offers(tid) == [] and fake.calls == []
    if words:
        assert row["auto_reply_state"] == "blocked" and words in row["auto_reply_reason"]
    else:
        assert row["auto_reply_state"] == "reopened"


def test_with_the_switch_off_there_is_no_offer(make_ticket, test_users, fake, lead_api):
    """The lead's switch stops the AI proposal and the reason names it."""
    _plan(test_users)
    lead_api.put("/api/settings/actions/plan_change", json={"enabled": False})
    tid = _ticket(make_ticket, test_users)
    auto_reply.consider(tid)
    assert "plan change proposal is switched off" in _row(tid)["auto_reply_reason"] and _offers(tid) == []


def test_the_card_appears_only_once_the_reply_is_sent_and_the_ticket_waits_for_the_customer(make_ticket, test_users, fake, customer_api):
    """Eligible and held: no card. After the fixed sender sends it: the card, and the ticket waits for the customer until they confirm the change, which solves it."""
    _plan(test_users)
    tid = _ticket(make_ticket, test_users)
    auto_reply.consider(tid)
    rid = auto_send.hold(tid)
    assert customer_api.get(f"/api/portal/tickets/{tid}").json()["plan_card"] is None
    db.execute("UPDATE replies SET send_after = DATEADD(MINUTE, -1, SYSUTCDATETIME()) WHERE id=?", (rid,))
    auto_send.send_due()
    assert _row(tid)["status"] == "waiting_customer"
    card = customer_api.get(f"/api/portal/tickets/{tid}").json()["plan_card"]
    assert card["status"] == "proposed" and card["can_confirm"] is True
    done = customer_api.post(f"/api/portal/actions/{card['id']}/confirm", json={"choice": "pause"})
    assert done.status_code == 200 and _row(tid)["status"] == "resolved" and _row(tid)["resolved_by"] == "customer"
