"""BR-29: the AI may auto-answer GENERAL billing and account questions when the lead's switch is on. Scripted fake AI, test database only."""
import json

import pytest

from app import auto_reply, auto_send, billing_info, config, db, reviewer_agent
from helpers import FakeClient, message, text
from llm import client as llm_client

EMAIL = "zz_billing@example.com"
DOCS = [("ZZ Lumo AI Pro pricing and plans", "Lumo AI Pro is billed monthly or yearly. Payment methods accepted are cards and PayPal."),
        ("ZZ Changing your email address", "You can change your email address in Settings under Account on the Lumo website.")]
PRICE = ("Lumo AI Pro price", "How much is Lumo AI Pro?")
EMAIL_Q = ("Change email", "How do I change my email address?")
READY = {"created_via": "portal", "status": "triaged", "category": "billing", "priority": "low", "sentiment": "neutral",
         "intent": "informational", "intent_confidence": 0.95, "is_english": 1, "injection_suspected": 0}
SEND = json.dumps({"verdict": "send", "reason": "The answer matches the pricing document.", "issues": []})
HOLD = json.dumps({"verdict": "hold", "reason": "The reply states a price that is not in the document.", "issues": ["price"]})
ALLOWED = "General billing question – allowed by the billing/account switch"
PERSON = "Billing ticket about the customer's own payment – a person answers"


class Scripted(FakeClient):
    """A fake client whose scripted items may also be exceptions, which are raised instead of returned."""

    def with_options(self, **options):
        """Records the per-call options and returns itself."""
        return self

    def create(self, **kwargs):
        """Records the request and returns or raises the next scripted item."""
        self.calls.append({**kwargs, "messages": list(kwargs.get("messages", []))})
        item = self.scripted.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _ai(reply="Lumo AI Pro is billed monthly or yearly [1]."):
    """Builds the auto-reply writer's answer."""
    return message(text(reply), stop_reason="end_turn")


def _verdict(raw):
    """Builds the reviewer's answer from raw text."""
    return message(text(raw), stop_reason="end_turn")


def _set(key, value):
    """Sets one app setting (inserting the row when missing)."""
    if db.query("SELECT 1 AS x FROM app_settings WHERE setting_key=?", (key,)):
        db.execute("UPDATE app_settings SET setting_value=? WHERE setting_key=?", (value, key))
    else:
        db.execute("INSERT app_settings (setting_key, setting_value, updated_by) VALUES (?,?,'test')", (key, value))


@pytest.fixture(autouse=True)
def _setup(test_users, monkeypatch):
    """Turns auto-reply and the billing switch on, the reviewer on, adds two help documents, and puts everything back afterwards."""
    db.execute("UPDATE users SET email=? WHERE id=?", (EMAIL, test_users["customer"]["id"]))
    _set("auto_reply_enabled", "1")
    _set("reviewer_enabled", "1")
    _set("billing_info_enabled", "1")
    for title, content in DOCS:
        db.execute("INSERT documents (title, content) VALUES (?,?)", (title, content))
    monkeypatch.setattr(config, "AUTO_REPLY_HOLD_MINUTES", 0)
    yield
    db.execute("UPDATE app_settings SET setting_value='0' WHERE setting_key IN ('auto_reply_enabled', 'reviewer_enabled')")
    db.execute("DELETE FROM app_settings WHERE setting_key='billing_info_enabled'")
    db.execute("DELETE FROM documents WHERE title LIKE 'ZZ%'")


@pytest.fixture
def new(make_ticket, test_users):
    """Creates a billing ticket that passes every cheap check, assigned to the test specialist."""
    def build(question=PRICE, **over):
        """Builds the ticket and returns its id."""
        tid = make_ticket(question[0], question[1], EMAIL)
        cols = {**READY, "assigned_to": test_users["specialist"]["id"], **over}
        db.execute(f"UPDATE tickets SET {', '.join(f'{k}=?' for k in cols)} WHERE id=?", (*cols.values(), tid))
        return tid
    return build


def _run(tid, *scripted, monkeypatch):
    """Runs the automatic reply path with the scripted AI answers and returns the fake client."""
    fake = Scripted(*scripted)
    monkeypatch.setattr(llm_client, "client", fake)
    auto_reply.consider(tid)
    auto_send.hold(tid)
    return fake


def _t(tid):
    """Reads one ticket row."""
    return db.query("SELECT * FROM tickets WHERE id=?", (tid,))[0]


def _check(tid, key):
    """Returns one stored check row of a ticket by key (or None)."""
    return next((c for c in json.loads(_t(tid)["auto_reply_checks"]) if c["key"] == key), None)


def test_with_the_switch_off_billing_and_account_tickets_behave_exactly_as_today(new, monkeypatch):
    """Billing and account tickets are blocked by the old category check, with no AI call, and nothing reaches the reviewer."""
    _set("billing_info_enabled", "0")
    monkeypatch.setattr(reviewer_agent, "review", lambda *a, **k: pytest.fail("the reviewer must not run"))
    for question, category in ((PRICE, "billing"), (EMAIL_Q, "account")):
        tid = new(question, category=category)
        fake = _run(tid, monkeypatch=monkeypatch)
        row = _t(tid)
        assert fake.calls == [] and row["auto_reply_state"] == "blocked"
        assert row["auto_reply_reason"] == f"Not sent automatically: {category} tickets are always handled by a person"
        assert _check(tid, "category")["text"] == row["auto_reply_reason"]


def test_a_missing_switch_row_means_off(new, monkeypatch):
    """A fresh database (no row) keeps today's behaviour."""
    db.execute("DELETE FROM app_settings WHERE setting_key='billing_info_enabled'")
    tid = new()
    assert _run(tid, monkeypatch=monkeypatch).calls == [] and "always handled by a person" in _t(tid)["auto_reply_reason"]


@pytest.mark.parametrize("question,category,reply", [
    (PRICE, "billing", "Lumo AI Pro is billed monthly or yearly [1]."),
    (EMAIL_Q, "account", "You can change your email address in Settings under Account on the Lumo website [2].")],
    ids=["price question (billing)", "change email (account)"])
def test_with_the_switch_on_a_general_question_is_answered_after_the_reviewer_checks_it(question, category, reply, new, monkeypatch):
    """A plain billing or account question passes, the reply is written and reviewed, then sent as any auto-reply."""
    tid = new(question, category=category)
    fake = _run(tid, _ai(reply), _verdict(SEND), monkeypatch=monkeypatch)
    row = _t(tid)
    assert len(fake.calls) == 2, "one call to write the reply and one for the reviewer"
    assert row["auto_reply_state"] == "sent" and _check(tid, "category")["text"] == f"General {category} question – allowed by the billing/account switch"
    assert _check(tid, "reviewer")["passed"]
    assert db.query("SELECT COUNT(*) AS n FROM audit_log WHERE ticket_id=? AND action='reviewer_approved'", (tid,))[0]["n"] == 1


@pytest.mark.parametrize("body,category", [
    ("I was charged twice for AI Pro, how do I fix it?", "billing"), ("Please refund my payment for AI Pro.", "billing"),
    ("My account was hacked, how do I get back in?", "account"), ("Invoice INV-30110 is wrong, what do I do?", "billing"),
    ("What was the amount of the charge on my card?", "billing"), ("I want my money back, how does that work?", "billing"),
    ("My payment failed, how do I pay again?", "billing"), ("Someone used my account without asking, what now?", "account"),
    ("How do I cancel my subscription?", "billing")])
def test_questions_about_the_customers_own_money_or_account_go_to_a_person(body, category, new, monkeypatch):
    """Own-payment and own-account questions are never eligible, never call the AI, and say so in plain words."""
    tid = new(("About my billing", body), category=category)
    fake = _run(tid, monkeypatch=monkeypatch)
    row = _t(tid)
    assert fake.calls == [] and row["auto_reply_state"] == "blocked"
    assert row["auto_reply_reason"].startswith("Not sent automatically:")
    assert db.query("SELECT COUNT(*) AS n FROM replies WHERE ticket_id=?", (tid,))[0]["n"] == 0
    if "cancel my subscription" not in body:
        assert row["auto_reply_reason"] == f"Not sent automatically: {PERSON}"


def test_a_billing_question_needs_ninety_percent_confidence(new, monkeypatch):
    """0.87 is enough for a normal question but not for a billing one; 0.90 passes."""
    low = new(intent_confidence=0.87)
    assert _run(low, monkeypatch=monkeypatch).calls == []
    reason = _t(low)["auto_reply_reason"]
    assert "0.87" in reason and "0.90 needed" in reason
    ok = new(intent_confidence=0.90)
    assert len(_run(ok, _ai(), _verdict(SEND), monkeypatch=monkeypatch).calls) == 2


def test_a_normal_question_still_needs_only_the_normal_confidence(new, monkeypatch):
    """The higher bar is only for billing and account tickets."""
    db.execute("INSERT documents (title, content) VALUES ('ZZ Quokka hours', 'The zzquokka desk is open nine to five.')")
    tid = new(("zzquokka hours", "When is the zzquokka desk open?"), category="shipping", intent_confidence=0.87)
    assert len(_run(tid, _ai("The zzquokka desk is open nine to five [3]."), _verdict(SEND), monkeypatch=monkeypatch).calls) == 2
    assert _t(tid)["auto_reply_state"] == "sent" and _check(tid, "category")["text"] == "Not a billing or account ticket"


def test_action_requests_still_use_the_self_service_actions(new, monkeypatch):
    """A password reset gets its fixed reply (no AI, no reviewer); a plan change with its action off is blocked, never answered here."""
    monkeypatch.setattr(reviewer_agent, "review", lambda *a, **k: pytest.fail("the reviewer must not run for a fixed reply"))
    reset = new(("Forgot password", "How do I reset my password?"), category="account", intent="needs_action", action_intent="password_reset")
    fake = _run(reset, monkeypatch=monkeypatch)
    assert fake.calls == [] and _t(reset)["auto_reply_prompt"].startswith("fixed:") and _check(reset, "category")["text"].startswith("An order, password")
    _set("action_plan_change_enabled", "0")
    plan = new(("Pause my plan", "Please pause my Lumo AI Pro plan."), category="billing", intent="needs_action", action_intent="plan_change")
    fake = _run(plan, monkeypatch=monkeypatch)
    row = _t(plan)
    assert fake.calls == [] and row["auto_reply_state"] == "blocked" and "plan change proposal is switched off" in row["auto_reply_reason"]
    db.execute("DELETE FROM app_settings WHERE setting_key='action_plan_change_enabled'")


def test_the_reviewer_always_checks_billing_replies_even_with_its_own_switch_off(new, monkeypatch):
    """With the reviewer switch off a billing reply is still reviewed, and the step list says it was forced on."""
    _set("reviewer_enabled", "0")
    tid = new()
    fake = _run(tid, _ai(), _verdict(SEND), monkeypatch=monkeypatch)
    assert len(fake.calls) == 2 and _t(tid)["auto_reply_state"] == "sent"
    forced = _check(tid, "reviewer_forced")
    assert forced and "always on for billing and account replies" in forced["text"]


def test_a_reviewer_hold_on_a_billing_reply_sends_nothing_and_gives_a_person_the_draft(new, test_users, monkeypatch):
    """The reviewer's hold routes the ticket to the assignee with the AI reply as a pending draft and a staff-only reason."""
    _set("reviewer_enabled", "0")
    tid = new()
    fake = _run(tid, _ai(), _verdict(HOLD), monkeypatch=monkeypatch)
    assert len(fake.calls) == 2 and db.query("SELECT COUNT(*) AS n FROM outbox WHERE ticket_id=?", (tid,))[0]["n"] == 0
    row = _t(tid)
    reply = db.query("SELECT * FROM replies WHERE ticket_id=?", (tid,))[0]
    assert reply["status"] == "pending" and row["status"] == "drafted" and row["assigned_to"] == test_users["specialist"]["id"]
    assert row["auto_reply_reason"].startswith("Held by reviewer:")


def test_a_failing_reviewer_holds_a_billing_reply_even_with_its_switch_off(new, monkeypatch):
    """If the reviewer cannot run, a billing reply is held, never sent unchecked."""
    _set("reviewer_enabled", "0")
    tid = new()
    fake = _run(tid, _ai(), TimeoutError("timed out"), monkeypatch=monkeypatch)
    assert len(fake.calls) == 2 and db.query("SELECT COUNT(*) AS n FROM outbox WHERE ticket_id=?", (tid,))[0]["n"] == 0
    assert _t(tid)["auto_reply_state"] == "blocked" and "Held by reviewer" in _t(tid)["auto_reply_reason"]


def test_other_replies_are_unchanged_when_the_reviewer_switch_is_off(new, monkeypatch):
    """The reviewer is forced on only for billing and account replies: a shipping reply with the reviewer off makes one call only."""
    _set("reviewer_enabled", "0")
    db.execute("INSERT documents (title, content) VALUES ('ZZ Quokka hours', 'The zzquokka desk is open nine to five.')")
    tid = new(("zzquokka hours", "When is the zzquokka desk open?"), category="shipping")
    fake = _run(tid, _ai("The zzquokka desk is open nine to five [3]."), monkeypatch=monkeypatch)
    assert len(fake.calls) == 1 and _check(tid, "reviewer_forced") is None


def test_the_switch_is_read_live_for_each_ticket_and_only_the_lead_can_change_it(new, lead_api, api, monkeypatch):
    """Switching on and off applies to the next ticket without a restart; changes are audited; a specialist is refused."""
    assert lead_api.get("/api/settings/billing-info").json() == {"enabled": True, "threshold": config.BILLING_INFO_THRESHOLD}
    assert lead_api.put("/api/settings/billing-info", json={"enabled": False}).json()["enabled"] is False
    assert _run(new(), monkeypatch=monkeypatch).calls == []
    assert lead_api.put("/api/settings/billing-info", json={"enabled": True}).json()["enabled"] is True
    assert len(_run(new(), _ai(), _verdict(SEND), monkeypatch=monkeypatch).calls) == 2
    rows = db.query("SELECT detail FROM audit_log WHERE action='settings_changed' AND detail LIKE 'billing_info_enabled%' ORDER BY id DESC")
    assert rows[0]["detail"] == "billing_info_enabled: off -> on" and rows[1]["detail"] == "billing_info_enabled: on -> off"
    assert api.get("/api/settings/billing-info").status_code == 403 and api.put("/api/settings/billing-info", json={"enabled": True}).status_code == 403


def test_the_general_question_helpers():
    """The own-money list catches the risky phrases and lets plain questions through."""
    for risky in ("I was charged twice", "refund me", "chargeback", "invoice INV-30110", "it cost $49", "my account is locked", "my payment failed"):
        assert billing_info.own_term(risky), risky
    for plain in ("How much is Lumo AI Pro?", "Which payment methods do you accept?", "When does my plan renew?", "What's included in AI Pro?",
                  "How do I change my email address?"):
        assert billing_info.own_term(plain) is None, plain
