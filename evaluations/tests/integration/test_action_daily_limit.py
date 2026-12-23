"""BR-27: fixed action replies (no AI) do not count toward the customer's daily limit of AI-written automatic replies; the AI ones still do."""
import json

import pytest

from app import auto_reply, db
from helpers import FakeClient, message, text
from llm import client as llm_client

EMAIL = "zz_daily@example.com"
READY = {"created_via": "portal", "status": "triaged", "category": "shipping", "priority": "low", "sentiment": "neutral", "intent": "needs_action",
         "intent_confidence": 0.93, "is_english": 1, "injection_suspected": 0}


@pytest.fixture
def world(test_users):
    """The test customer with a packed order, an active plan, an invoice and an email; auto-reply on; everything removed afterwards."""
    a = test_users["customer"]["id"]
    db.execute("UPDATE users SET email=? WHERE id=?", (EMAIL, a))
    db.execute("UPDATE app_settings SET setting_value='1' WHERE setting_key='auto_reply_enabled'")
    for table in ("orders", "subscriptions", "invoices"):
        db.execute(f"DELETE FROM {table} WHERE customer_id=?", (a,))
    oid = db.execute("INSERT orders (customer_id, items, total, status, shipping_address, estimated_delivery) VALUES (?, 'Lumo Glasses', 349, 'packed', 'ZZ-ADDR', '2027-01-05')", (a,))
    number = db.query("SELECT order_number FROM orders WHERE id=?", (oid,))[0]["order_number"]
    db.execute("INSERT subscriptions (customer_id, plan_code, status, renews_at) VALUES (?, 'ai_pro_monthly', 'active', '2027-02-01')", (a,))
    db.execute("INSERT invoices (customer_id, description, amount) VALUES (?, 'Lumo Glasses', 349)", (a,))
    yield {"a": a, "number": number}
    db.execute("DELETE FROM pending_actions WHERE customer_id=?", (a,))
    for table in ("orders", "subscriptions", "invoices"):
        db.execute(f"DELETE FROM {table} WHERE customer_id=?", (a,))
    db.execute("UPDATE users SET email=NULL WHERE id=?", (a,))
    db.execute("DELETE FROM outbox WHERE kind <> 'reply'")
    db.execute("UPDATE app_settings SET setting_value='0' WHERE setting_key='auto_reply_enabled'")


def _ticket(world, make_ticket, subject, body, **over):
    """Creates a triaged portal ticket of the test customer with column overrides."""
    tid = make_ticket(subject, body, EMAIL)
    cols = {**READY, "customer_user_id": world["a"], **over}
    db.execute(f"UPDATE tickets SET {', '.join(f'{k}=?' for k in cols)} WHERE id=?", (*cols.values(), tid))
    return tid


def _state(tid):
    """Returns a ticket's automatic reply state and its recorded reason."""
    r = db.query("SELECT auto_reply_state, auto_reply_reason FROM tickets WHERE id=?", (tid,))[0]
    return r["auto_reply_state"], r["auto_reply_reason"]


def _ai_reply(monkeypatch, number):
    """Installs a fake client that answers an order status question from the order facts only."""
    client = FakeClient(*[message(text(f"Your order {number} is packed, not shipped yet [1]."), stop_reason="end_turn") for _ in range(8)])
    monkeypatch.setattr(llm_client, "client", client)
    return client


def test_one_customer_gets_all_five_action_replies_in_one_day(world, make_ticket, monkeypatch):
    """Order status (AI), password, plan, address and invoice (fixed) are all eligible for the same customer on the same day."""
    _ai_reply(monkeypatch, world["number"])
    n = world["number"]
    tickets = [
        _ticket(world, make_ticket, "Where is my order", f"Where is {n}?", action_intent="order_status"),
        _ticket(world, make_ticket, "Forgot password", "I forgot my password", action_intent="password_reset", category="account"),
        _ticket(world, make_ticket, "Pause my plan", "Please pause my AI Pro plan", action_intent="plan_change", category="billing"),
        _ticket(world, make_ticket, "Change address", f"Please change the delivery address of {n}", action_intent="address_change"),
        _ticket(world, make_ticket, "Invoice copy", "Please resend my invoice", action_intent="invoice_resend", category="billing"),
    ]
    for tid in tickets:
        auto_reply.consider(tid)
    assert [_state(t)[0] for t in tickets] == ["eligible"] * 5, [_state(t) for t in tickets]


def test_fixed_replies_never_count_but_ai_replies_still_hit_the_limit(world, make_ticket, monkeypatch):
    """After five fixed replies a first AI reply is still allowed; after three AI replies the fourth is held back, while a fixed reply still goes through."""
    fake = _ai_reply(monkeypatch, world["number"])
    for i in range(5):
        auto_reply.consider(_ticket(world, make_ticket, "Pause my plan", f"Please pause my AI Pro plan {i}", action_intent="plan_change", category="billing"))
    ai = [_ticket(world, make_ticket, "Where is my order", f"Where is {world['number']}? {i}", action_intent="order_status") for i in range(4)]
    for tid in ai:
        auto_reply.consider(tid)
    states = [_state(t) for t in ai]
    assert [s[0] for s in states] == ["eligible"] * 3 + ["blocked"] and "already has 3 automatic replies" in states[3][1]
    assert len(fake.calls) == 3
    fixed = _ticket(world, make_ticket, "Invoice copy", "Please resend my invoice", action_intent="invoice_resend", category="billing")
    auto_reply.consider(fixed)
    assert _state(fixed)[0] == "eligible"
    assert json.loads(db.query("SELECT auto_reply_checks FROM tickets WHERE id=?", (fixed,))[0]["auto_reply_checks"])
