"""BR-27 step A6: the order status path of the automatic reply. Scripted fake AI, real test database, never any live call."""
import json

import pytest

from app import agent, auto_reply, db, order_reply
from helpers import FakeClient, message, text, tool_use
from llm import client as llm_client

SECRET_ADDRESS = "ZZ-SECRET-ADDRESS 99 Hidden Road"
EMAIL = "zz_orderreply@example.com"
READY = {"created_via": "portal", "status": "triaged", "category": "shipping", "priority": "low", "sentiment": "neutral",
         "intent": "needs_action", "intent_confidence": 0.93, "action_intent": "order_status", "is_english": 1, "injection_suspected": 0}


@pytest.fixture(autouse=True)
def _clean_up(test_users):
    """Switches auto-reply on for the test and puts everything back afterwards (switch off, no orders left for the test customers)."""
    db.execute("UPDATE app_settings SET setting_value='1' WHERE setting_key='auto_reply_enabled'")
    yield
    db.execute("UPDATE app_settings SET setting_value='0' WHERE setting_key='auto_reply_enabled'")
    db.execute("DELETE FROM users WHERE username='zz_orders_other'")
    db.execute("DELETE FROM orders WHERE customer_id=?", (test_users["customer"]["id"],))


@pytest.fixture
def world(test_users):
    """The test customer (A) and another customer (B) whose order numbers A must never see; returns helpers to add orders and tickets."""
    from app.auth import hash_password
    a = test_users["customer"]["id"]
    db.execute("DELETE FROM users WHERE username='zz_orders_other'")
    b = db.execute("INSERT users (username, display_name, password_hash, role, email) VALUES ('zz_orders_other','Other',?,'customer','zz_orders_other@example.com')",
                   (hash_password("longenough1"),))
    db.execute("DELETE FROM orders WHERE customer_id=?", (a,))

    def order(cid, status="shipped"):
        """Adds an order with a secret address and fixed dates; returns its number."""
        oid = db.execute("INSERT orders (customer_id, items, total, status, carrier, tracking_number, shipping_address, shipped_at, estimated_delivery) "
                         "VALUES (?, 'Lumo Glasses (clear lenses)', 349, ?, 'DHL', 'TRK778899', ?, '2027-01-01 10:00', '2027-01-05')", (cid, status, SECRET_ADDRESS))
        return db.query("SELECT order_number FROM orders WHERE id=?", (oid,))[0]["order_number"]

    def ticket(make_ticket, subject="Where is my order", body="Where is my order?", cid=a, **over):
        """Creates a ticket owned by a customer that passes every cheap check, with column overrides."""
        tid = make_ticket(subject, body, EMAIL)
        cols = {**READY, "customer_user_id": cid, **over}
        db.execute(f"UPDATE tickets SET {', '.join(f'{k}=?' for k in cols)} WHERE id=?", (*cols.values(), tid))
        return tid
    return {"a": a, "b": b, "order": order, "ticket": ticket}


def _fake(monkeypatch, answer):
    """Installs a scripted fake client with one plain-text answer and returns it."""
    client = FakeClient(message(text(answer), stop_reason="end_turn"))
    monkeypatch.setattr(llm_client, "client", client)
    return client


def _row(tid):
    """Reads one ticket row."""
    return db.query("SELECT * FROM tickets WHERE id=?", (tid,))[0]


def _checks(tid):
    """Returns the stored check rows of a ticket."""
    return json.loads(_row(tid)["auto_reply_checks"])


def _good(number):
    """A reply that states only facts from the order, with its own date in the allowed form."""
    return f"Your order {number} has shipped with DHL, tracking number TRK778899 [1]. It is expected on 5 January 2027 [1]."


# ------------------------------------------------------------------ the happy path
def test_a_shipped_order_the_customer_names_gets_a_reply_from_the_order_facts(world, make_ticket, monkeypatch):
    """Eligible: one AI call, the order line is a check, the reply keeps its own date and tracking number and ends with the footer."""
    number = world["order"](world["a"])
    tid = world["ticket"](make_ticket, body=f"Where is order {number}? It said shipped.")
    fake = _fake(monkeypatch, _good(number))
    auto_reply.consider(tid)
    row = _row(tid)
    assert row["auto_reply_state"] == "eligible" and len(fake.calls) == 1
    assert "TRK778899" in row["auto_reply_text"] and "5 January 2027" in row["auto_reply_text"] and "[1]" not in row["auto_reply_text"]
    assert row["auto_reply_text"].endswith("Not quite right? Use the buttons below your reply.")
    texts = {c["key"]: c["text"] for c in _checks(tid)}
    assert texts["order"] == f"Order looked up: {number} · shipped" and texts["intent"] == "Read as an order status question"
    assert "category is allowed" in texts["category"]
    assert row["auto_reply_prompt"].startswith("auto_reply_order_system:v1,auto_reply_user:v1")
    assert json.loads(row["auto_reply_sources"]) == []      # the order is not a document: no document id is stored


def test_the_ai_sees_the_order_facts_but_never_the_address_the_email_or_the_price(world, make_ticket, monkeypatch):
    """The one request carries the number, carrier and tracking but not the address, the customer's email or the total."""
    number = world["order"](world["a"])
    tid = world["ticket"](make_ticket, body=f"Where is {number}?")
    fake = _fake(monkeypatch, _good(number))
    auto_reply.consider(tid)
    sent = json.dumps(fake.calls[0]["messages"], default=str) + json.dumps(fake.calls[0].get("system"), default=str)
    assert number in sent and "TRK778899" in sent and "5 January 2027" in sent
    assert SECRET_ADDRESS not in sent and EMAIL not in sent and "349" not in sent


def test_with_no_number_named_the_customers_only_order_is_used(world, make_ticket, monkeypatch):
    """One order on the account and none named: that order is looked up (audited as a count, then a lookup)."""
    number = world["order"](world["a"])
    tid = world["ticket"](make_ticket)
    _fake(monkeypatch, _good(number))
    auto_reply.consider(tid)
    assert _row(tid)["auto_reply_state"] == "eligible"
    rows = db.query("SELECT actor, detail FROM audit_log WHERE ticket_id=? AND action='order_lookup' ORDER BY id", (tid,))
    assert [r["actor"] for r in rows] == ["auto_reply", "auto_reply"] and "orders_on_account=1" in rows[0]["detail"] and f"order={number} found=True" in rows[1]["detail"]


@pytest.mark.parametrize("status", ["placed", "packed", "out_for_delivery", "delivered"])
def test_every_routine_status_can_be_answered(status, world, make_ticket, monkeypatch):
    """Placed, packed, out for delivery and delivered orders pass the order checks."""
    number = world["order"](world["a"], status)
    tid = world["ticket"](make_ticket, body=f"Status of {number} please")
    _fake(monkeypatch, _good(number))
    auto_reply.consider(tid)
    assert _row(tid)["auto_reply_state"] == "eligible"


def test_a_billing_category_does_not_block_an_order_status_question(world, make_ticket, monkeypatch):
    """The category rule is lifted for this action intent (the point of the step); other blocks still apply."""
    number = world["order"](world["a"])
    tid = world["ticket"](make_ticket, body=f"Where is {number}?", category="billing")
    _fake(monkeypatch, _good(number))
    auto_reply.consider(tid)
    assert _row(tid)["auto_reply_state"] == "eligible"


# ------------------------------------------------------------------ always a person
def _blocked(tid, fake, reason_part):
    """Asserts the ticket was blocked with this wording, with no AI call and no reply row."""
    row = _row(tid)
    assert row["auto_reply_state"] == "blocked" and reason_part in row["auto_reply_reason"], row["auto_reply_reason"]
    assert fake.calls == []
    assert db.query("SELECT COUNT(*) AS n FROM replies WHERE ticket_id=?", (tid,))[0]["n"] == 0


@pytest.mark.parametrize("status,words", [("delayed", "delayed"), ("lost", "lost in transit"), ("returned", "returned")])
def test_a_delayed_lost_or_returned_order_goes_to_a_person(status, words, world, make_ticket, monkeypatch):
    """The order is found and shown in the checks, then the state rule sends it to a person, with no AI call."""
    number = world["order"](world["a"], status)
    tid = world["ticket"](make_ticket, body=f"Where is {number}?")
    fake = _fake(monkeypatch, "unused")
    auto_reply.consider(tid)
    _blocked(tid, fake, f"the order is {words}")
    assert any(c["text"] == f"Order looked up: {number} · {status}" for c in _checks(tid))


def test_several_orders_and_none_named_goes_to_a_person(world, make_ticket, monkeypatch):
    """Two orders on the account and no number in the text: no guessing."""
    world["order"](world["a"])
    world["order"](world["a"], "packed")
    tid = world["ticket"](make_ticket)
    fake = _fake(monkeypatch, "unused")
    auto_reply.consider(tid)
    _blocked(tid, fake, "the account has several orders and the ticket names none")


def test_no_order_on_the_account_goes_to_a_person(world, make_ticket, monkeypatch):
    """A customer with no order at all gets a person."""
    tid = world["ticket"](make_ticket)
    fake = _fake(monkeypatch, "unused")
    auto_reply.consider(tid)
    _blocked(tid, fake, "the account has no order")


def test_more_than_one_named_order_goes_to_a_person(world, make_ticket, monkeypatch):
    """Naming two orders is not a plain status question."""
    one, two = world["order"](world["a"]), world["order"](world["a"], "packed")
    tid = world["ticket"](make_ticket, body=f"Where are {one} and {two}?")
    fake = _fake(monkeypatch, "unused")
    auto_reply.consider(tid)
    _blocked(tid, fake, "names more than one order")


@pytest.mark.parametrize("make_number", [lambda w: w["order"](w["b"]), lambda w: "LUMO-99999"], ids=["someone elses order", "unknown order"])
def test_someone_elses_or_an_unknown_order_is_not_found_with_no_detail(make_number, world, make_ticket, monkeypatch):
    """Cross-customer leakage is zero: the outcome words, checks and audit rows never contain the other customer's order details."""
    world["order"](world["a"])
    foreign = make_number(world)
    tid = world["ticket"](make_ticket, body=f"Where is {foreign}?")
    fake = _fake(monkeypatch, "unused")
    auto_reply.consider(tid)
    _blocked(tid, fake, "the order was not found for this customer")
    everything = json.dumps(dict(_row(tid)), default=str) + json.dumps(
        db.query("SELECT detail, outcome FROM audit_log WHERE ticket_id=?", (tid,)), default=str)
    assert "TRK778899" not in everything and SECRET_ADDRESS not in everything and "shipped" not in _row(tid)["auto_reply_reason"]


def test_a_ticket_not_linked_to_an_account_goes_to_a_person(world, make_ticket, monkeypatch):
    """No customer id means no ownership can be proved."""
    tid = world["ticket"](make_ticket, cid=None)
    fake = _fake(monkeypatch, "unused")
    auto_reply.consider(tid)
    _blocked(tid, fake, "not linked to a customer account")


@pytest.mark.parametrize("over,words", [
    ({"sentiment": "negative"}, "customer sounds upset"),
    ({"priority": "high"}, "high priority"),
    ({"intent_confidence": 0.5}, "not sure enough it is an order status question"),
    ({"is_english": 0}, "not in English"),
    ({"injection_suspected": 1}, "trying to instruct the AI"),
], ids=["angry", "high priority", "low confidence", "not English", "injection"])
def test_the_existing_checks_still_apply_to_order_questions(over, words, world, make_ticket, monkeypatch):
    """An angry, urgent, unsure, non-English or suspicious order question goes to a person before any lookup."""
    number = world["order"](world["a"])
    tid = world["ticket"](make_ticket, body=f"Where is {number}?", **over)
    fake = _fake(monkeypatch, "unused")
    auto_reply.consider(tid)
    _blocked(tid, fake, words)
    assert db.query("SELECT COUNT(*) AS n FROM audit_log WHERE ticket_id=? AND action='order_lookup'", (tid,))[0]["n"] == 0


@pytest.mark.parametrize("body", ["I want a refund for order {n}, where is it?", "Where is {n}? I want my money back", "{n} is late, I will start a dispute"])
def test_refund_and_money_wording_goes_to_a_person(body, world, make_ticket, monkeypatch):
    """The blocked-topic list still applies."""
    number = world["order"](world["a"])
    tid = world["ticket"](make_ticket, body=body.format(n=number))
    fake = _fake(monkeypatch, "unused")
    auto_reply.consider(tid)
    _blocked(tid, fake, "blocked topic")


def test_a_reopened_ticket_is_never_decided_again_and_nothing_is_looked_up(world, make_ticket, monkeypatch):
    """The state reopened is final, so no lookup and no AI call happen."""
    number = world["order"](world["a"])
    tid = world["ticket"](make_ticket, body=f"Where is {number}?", auto_reply_state="reopened")
    fake = _fake(monkeypatch, "unused")
    auto_reply.consider(tid)
    assert _row(tid)["auto_reply_state"] == "reopened" and fake.calls == []
    assert db.query("SELECT COUNT(*) AS n FROM audit_log WHERE ticket_id=? AND action='order_lookup'", (tid,))[0]["n"] == 0


@pytest.mark.parametrize("kind", ["none"])
def test_the_other_action_intents_are_not_automated_yet(kind, world, make_ticket, monkeypatch):
    """Until their steps exist they follow the old rules: a needs_action ticket goes to a person, with no lookup."""
    number = world["order"](world["a"])
    tid = world["ticket"](make_ticket, body=f"About {number}", action_intent=kind)
    fake = _fake(monkeypatch, "unused")
    auto_reply.consider(tid)
    _blocked(tid, fake, "did not read it as a plain question")


# ------------------------------------------------------------------ the reply is checked against the facts
@pytest.mark.parametrize("answer,words", [
    ("Your order is on its way with DHL [1]. It is expected on 9 January 2027 [1].", "calendar date"),
    ("Your order is on its way [1]. It will arrive soon [1].", "makes a promise"),
    ("Your order is on its way [1]. It should arrive soon [1].", "makes a promise"),
    ("Your order is on its way [1]. We will keep you posted [1].", "makes a promise"),
    ("Your order is on its way [1]. Order LUMO-12345 is also on its way [1].", "different order (LUMO-12345)"),
    ("Your order is on its way [1] within 2 working days [1].", "time frame"),
], ids=["invented date", "will arrive", "should arrive", "we will", "other order number", "invented time frame"])
def test_a_reply_that_goes_beyond_the_stored_facts_is_blocked(answer, words, world, make_ticket, monkeypatch):
    """Dates other than the order's own, promises, another order's number and made-up time frames all block the reply."""
    number = world["order"](world["a"])
    tid = world["ticket"](make_ticket, body=f"Where is {number}?")
    _fake(monkeypatch, answer)
    auto_reply.consider(tid)
    row = _row(tid)
    assert row["auto_reply_state"] == "blocked" and words in row["auto_reply_reason"], row["auto_reply_reason"]


def test_a_reply_that_cites_nothing_or_says_not_found_is_blocked(world, make_ticket, monkeypatch):
    """No citation, or the AI's own not-found sentence, goes to a person."""
    number = world["order"](world["a"])
    for answer in ("Your order is on its way.", "I couldn't find this in the documents."):
        tid = world["ticket"](make_ticket, body=f"Where is {number}?")
        _fake(monkeypatch, answer)
        auto_reply.consider(tid)
        assert _row(tid)["auto_reply_state"] == "blocked"


def test_an_eligible_order_reply_is_held_like_any_other_and_cites_no_document_id(world, make_ticket, monkeypatch):
    """The existing hold turns it into a held reply with no document sources; nothing is sent."""
    from app import auto_send
    number = world["order"](world["a"])
    tid = world["ticket"](make_ticket, body=f"Where is {number}?")
    _fake(monkeypatch, _good(number))
    auto_reply.consider(tid)
    rid = auto_send.hold(tid)
    assert rid and _row(tid)["auto_reply_state"] == "held"
    reply = db.query("SELECT status, source, sources FROM replies WHERE id=?", (rid,))[0]
    assert (reply["status"], reply["source"], json.loads(reply["sources"])) == ("held", "ai", [])
    assert db.query("SELECT COUNT(*) AS n FROM outbox WHERE ticket_id=?", (tid,))[0]["n"] == 0


# ------------------------------------------------------------------ the pieces
def test_the_facts_document_has_no_address_price_or_email_and_dates_in_one_form(world):
    """facts_document and allowed_dates use exactly the allowed forms."""
    number = world["order"](world["a"])
    found = __import__("app.lumo", fromlist=["lumo"]).get_order_status(world["a"], number, "test")
    doc = order_reply.facts_document(found)
    assert doc["id"] is None and doc["title"] == f"Your order {number}"
    for line in (f"Order number: {number}", "Carrier: DHL", "Tracking number: TRK778899", "Shipped on: 1 January 2027", "Expected delivery date: 5 January 2027"):
        assert line in doc["content"]
    assert SECRET_ADDRESS not in doc["content"] and "349" not in doc["content"]
    assert order_reply.allowed_dates(found) == ["1 January 2027", "5 January 2027"]


@pytest.mark.parametrize("iso,want", [("2027-01-05", "5 January 2027"), ("2027-01-01T10:00:00Z", "1 January 2027"), (None, None)])
def test_fmt_date(iso, want):
    """Dates and times become D Month YYYY; nothing stays nothing."""
    assert order_reply.fmt_date(iso) == want


# ------------------------------------------------------------------ triage stores the action intent
def _answer(**over):
    """A valid record_triage answer, with overrides."""
    return {"category": "shipping", "priority": "low", "sentiment": "neutral", "summary": "Asks where order LUMO-20791 is.", "similar_ticket_id": None,
            "assignee": None, "reason": "r", "intent": "needs_action", "intent_confidence": 0.9, "action_intent": "order_status", "is_english": True,
            "injection_suspected": False, **over}


@pytest.mark.parametrize("given,stored", [("order_status", "order_status"), ("password_reset", "password_reset"), ("invoice_resend", "invoice_resend"),
                                          ("refund", "none"), ("", "none"), (None, "none"), (5, "none"), ("ORDER_STATUS", "none")])
def test_triage_stores_a_valid_action_intent_and_anything_else_becomes_none(given, stored, make_ticket):
    """Allowed values are kept; unknown, empty, wrong-type or wrongly-cased values become none."""
    tid = make_ticket("Where is it", "Where is my order LUMO-20791?", EMAIL)
    agent.apply_triage(tid, [tool_use("record_triage", _answer(action_intent=given))], "v8")
    assert _row(tid)["action_intent"] == stored


def test_an_answer_without_the_field_is_stored_as_none(make_ticket):
    """Older-style answers (no action_intent key) still work and are treated as none."""
    tid = make_ticket("Where is it", "Where is my order?", EMAIL)
    answer = _answer()
    del answer["action_intent"]
    agent.apply_triage(tid, [tool_use("record_triage", answer)], "v8")
    assert _row(tid)["action_intent"] == "none"


def test_the_tool_schema_requires_the_field_with_the_seven_values():
    """action_intent is required, static and limited to the six allowed values."""
    schema = agent.TRIAGE_TOOL["input_schema"]
    assert "action_intent" in schema["required"]
    assert schema["properties"]["action_intent"]["enum"] == ["order_status", "password_reset", "plan_change", "address_change", "invoice_resend", "warranty_lookup", "none"]


def test_migration_018_is_safe_to_apply_again():
    """Re-running the migrations keeps the column and its check."""
    import migrate
    from app import config
    migrate.run(conn=config.DB_CONN)
    assert db.query("SELECT COUNT(*) AS n FROM sys.columns WHERE object_id=OBJECT_ID('dbo.tickets') AND name='action_intent'")[0]["n"] == 1


def test_the_order_status_switch_turns_off_only_the_ai_order_reply(world, make_ticket, monkeypatch, lead_api):
    """Off: an order status ticket goes to a person and says why, with no AI call; the switch is listed for the lead and defaults on in development."""
    assert lead_api.get("/api/settings/actions").json()["order_status"] == {"title": "AI order status reply", "enabled": True}
    assert lead_api.put("/api/settings/actions/order_status", json={"enabled": False}).status_code == 200
    try:
        number = world["order"](world["a"])
        tid = world["ticket"](make_ticket, body=f"Where is {number}?")
        fake = _fake(monkeypatch, _good(number))
        auto_reply.consider(tid)
        _blocked(tid, fake, "order status reply is switched off")
    finally:
        db.execute("DELETE FROM app_settings WHERE setting_key='action_order_status_enabled'")
