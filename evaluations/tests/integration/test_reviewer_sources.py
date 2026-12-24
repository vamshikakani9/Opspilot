"""The reviewer sees the looked-up order record as a source and never sees the fixed system lines. Scripted fake AI, test database only."""
import json
import re

import pytest

from app import auto_reply, auto_send, config, db, reviewer_agent
from helpers import FakeClient, message, text
from llm import client as llm_client

EMAIL = "zz_revsrc@example.com"
READY = {"created_via": "portal", "status": "triaged", "category": "shipping", "priority": "low", "sentiment": "neutral",
         "intent": "needs_action", "intent_confidence": 0.93, "action_intent": "order_status", "is_english": 1, "injection_suspected": 0}
SEND = json.dumps({"verdict": "send", "reason": "Every fact comes from the order record.", "issues": []})
HOLD = json.dumps({"verdict": "hold", "reason": "The reply gives a date that no source states.", "issues": ["date"]})
DATE = re.compile(r"\b\d{1,2} (?:January|February|March|April|May|June|July|August|September|October|November|December) \d{4}\b")


class Rule(FakeClient):
    """A fake that plays the writer once, then judges like a careful reviewer: hold on a date missing from the sources or on the fixed footer."""

    def __init__(self, writer_text):
        """Keeps the writer's text and starts with no recorded calls."""
        super().__init__()
        self.writer_text = writer_text

    def with_options(self, **options):
        """Accepts the per-call options and returns itself."""
        return self

    def create(self, **kwargs):
        """Writes the reply on the first call; on the next call returns send or hold from the reviewer prompt."""
        self.calls.append({**kwargs, "messages": list(kwargs.get("messages", []))})
        if len(self.calls) == 1:
            return message(text(self.writer_text), stop_reason="end_turn")
        prompt = kwargs["messages"][0]["content"]
        draft = prompt.split("<draft_reply>")[1].split("</draft_reply>")[0]
        sources = prompt.split("<sources>")[-1] if "<sources>" in prompt else prompt.split("<documents>")[-1]
        invented = [d for d in DATE.findall(draft) if d not in sources]
        bad = bool(invented) or "Not quite right" in draft or "buttons below" in draft
        return message(text(HOLD if bad else SEND), stop_reason="end_turn")


@pytest.fixture(autouse=True)
def _setup(test_users, monkeypatch):
    """Turns auto-reply and the reviewer on, holds nothing back, and puts everything back (settings, orders) afterwards."""
    db.execute("UPDATE app_settings SET setting_value='1' WHERE setting_key IN ('auto_reply_enabled', 'reviewer_enabled')")
    monkeypatch.setattr(config, "AUTO_REPLY_HOLD_MINUTES", 0)
    db.execute("DELETE FROM orders WHERE customer_id=?", (test_users["customer"]["id"],))
    yield
    db.execute("UPDATE app_settings SET setting_value='0' WHERE setting_key IN ('auto_reply_enabled', 'reviewer_enabled')")
    db.execute("DELETE FROM orders WHERE customer_id=?", (test_users["customer"]["id"],))


@pytest.fixture
def order_ticket(make_ticket, test_users):
    """Creates a shipped order for the test customer and an order-status ticket for it; returns (ticket id, order number)."""
    cid = test_users["customer"]["id"]
    oid = db.execute("INSERT orders (customer_id, items, total, status, carrier, tracking_number, shipping_address, shipped_at, estimated_delivery) "
                     "VALUES (?, 'Lumo Glasses', 349, 'shipped', 'DHL', 'TRK778899', 'ZZ Hidden Road 1', '2027-01-01 10:00', '2027-01-05')", (cid,))
    number = db.query("SELECT order_number FROM orders WHERE id=?", (oid,))[0]["order_number"]
    tid = make_ticket("Where is my order", f"Where is my order {number}?", EMAIL)
    cols = {**READY, "customer_user_id": cid, "assigned_to": test_users["specialist"]["id"]}
    db.execute(f"UPDATE tickets SET {', '.join(f'{k}=?' for k in cols)} WHERE id=?", (*cols.values(), tid))
    return tid, number


def _run(tid, fake, monkeypatch):
    """Runs the automatic reply path with the fake client and returns it."""
    monkeypatch.setattr(llm_client, "client", fake)
    auto_reply.consider(tid)
    auto_send.hold(tid)
    return fake


def _good(number):
    """A reply that states only facts from the order record."""
    return f"Your order {number} has shipped with DHL, tracking number TRK778899 [1]. It is expected on 5 January 2027 [1]."


def test_an_order_status_reply_is_reviewed_with_its_record_and_approved(order_ticket, monkeypatch):
    """The reviewer is given the order record as a source and approves a reply whose date comes from it; the reply is sent."""
    tid, number = order_ticket
    fake = _run(tid, Rule(_good(number)), monkeypatch)
    assert len(fake.calls) == 2
    prompt = fake.calls[1]["messages"][0]["content"]
    for fact in (f"Order number: {number}", "Status: shipped", "Tracking number: TRK778899", "Expected delivery date: 5 January 2027"):
        assert fact in prompt
    assert "ZZ Hidden Road" not in prompt and EMAIL not in prompt
    row = db.query("SELECT auto_reply_state FROM tickets WHERE id=?", (tid,))[0]
    assert row["auto_reply_state"] == "sent"
    assert db.query("SELECT COUNT(*) AS n FROM audit_log WHERE ticket_id=? AND action='reviewer_approved'", (tid,))[0]["n"] == 1


def test_the_new_reviewer_prompt_says_record_facts_are_supported_not_promises(order_ticket, monkeypatch):
    """The reviewer's instructions are version 2 and state that facts from looked-up records are supported."""
    tid, number = order_ticket
    fake = _run(tid, Rule(_good(number)), monkeypatch)
    system = fake.calls[1]["system"]
    assert "NOT a promise" in system and "records looked up for this customer" in system
    assert "reviewer_system:v2" in db.query("SELECT detail FROM audit_log WHERE ticket_id=? AND action='reviewer_approved'", (tid,))[0]["detail"]


def test_the_fixed_footer_and_note_are_never_shown_to_the_reviewer_but_stay_in_the_reply(order_ticket, monkeypatch):
    """The footer alone never causes a hold: the reviewer's draft has none of it, while the stored and sent reply still ends with it."""
    tid, number = order_ticket
    fake = _run(tid, Rule(_good(number)), monkeypatch)
    prompt = fake.calls[1]["messages"][0]["content"]
    draft = prompt.split("<draft_reply>")[1].split("</draft_reply>")[0]
    assert "Not quite right" not in draft and "buttons below" not in draft and "Answered instantly" not in draft
    sent = db.query("SELECT draft, status FROM replies WHERE ticket_id=?", (tid,))[0]
    assert sent["status"] == "sent" and sent["draft"].endswith(config.AUTO_REPLY_FOOTER)


def test_strip_fixed_removes_only_the_system_lines():
    """The footer and the AI note are cut; the AI's own words stay."""
    raw = f"Your order has shipped.\n\n{config.AUTO_REPLY_FOOTER}\nAnswered instantly by our AI assistant"
    assert reviewer_agent.strip_fixed(raw) == "Your order has shipped."
    assert reviewer_agent.strip_fixed("Plain answer.") == "Plain answer."


def test_a_reply_that_invents_a_date_no_source_states_is_still_held(order_ticket, test_users, monkeypatch):
    """A date missing from every source is a hold; the ticket goes to its person with the draft and nothing is sent."""
    tid, number = order_ticket
    ticket = db.query("SELECT * FROM tickets WHERE id=?", (tid,))[0]
    record = {"id": None, "title": f"Your order {number}", "content": f"Order number: {number}\nExpected delivery date: 5 January 2027"}
    monkeypatch.setattr(llm_client, "client", Rule(""))
    llm_client.client.calls.append({})   # skip the writer step of the fake: this call is the reviewer's
    draft = f"Your order {number} will arrive on 9 February 2027."
    verdict = reviewer_agent.review(ticket, draft, [record])
    assert verdict["verdict"] == "hold"
    checks: list[dict] = []
    monkeypatch.setattr(llm_client, "client", Rule(""))
    llm_client.client.calls.append({})
    held = reviewer_agent.holds(tid, ticket, [record], draft, [], checks, lambda *a, **k: None)
    assert held is True and db.query("SELECT COUNT(*) AS n FROM outbox WHERE ticket_id=?", (tid,))[0]["n"] == 0
    assert db.query("SELECT status FROM replies WHERE ticket_id=?", (tid,))[0]["status"] == "pending"


def test_documents_are_still_limited_to_the_cited_ones_plus_records(monkeypatch):
    """Uncited documents stay out of the reviewer's sources; a record with no id is always included."""
    seen = {}
    monkeypatch.setattr(reviewer_agent, "review", lambda ticket, draft, snippets: seen.update(titles=[d["title"] for d in snippets]) or
                        {"verdict": "send", "reason": "ok", "issues": [], "prompts": "x"})
    docs = [{"id": None, "title": "record", "content": "a"}, {"id": 1, "title": "cited", "content": "b"}, {"id": 2, "title": "other", "content": "c"}]
    reviewer_agent.holds(0, {"subject": "s", "body": "b"}, docs, "text", [{"id": 1, "title": "cited"}], [], lambda *a, **k: None)
    assert seen["titles"] == ["record", "cited"]
