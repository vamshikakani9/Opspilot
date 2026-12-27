"""Phase A2 action 1, the warranty lookup: a fixed reply from the customer's own orders, for a ticket and for the live chat.
Scripted fake AI, the real test database, never any live call."""
import json
import re
from datetime import UTC, date, datetime, timedelta

import pytest

from app import action_settings, agent, auth, chat_pipeline, config, db, live_chat, warranty_reply
from helpers import FakeClient, message, signed_in_client, tool_use
from llm import client as llm_client

SECRET_ADDRESS = "ZZ-SECRET-ADDRESS 99 Hidden Road"
EMAIL = "zz_warranty@example.com"
KEY = "action_warranty_lookup_enabled"
MSG = "/api/portal/chat/messages"
READY = {"created_via": "portal", "status": "triaged", "category": "shipping", "priority": "low", "sentiment": "neutral",
         "intent": "needs_action", "intent_confidence": 0.93, "action_intent": "warranty_lookup", "is_english": 1, "injection_suspected": 0}
LEAKS = ("claude", "anthropic", "confidence", "reviewer", "verdict", "outcome", "checks", "SECRET", "Hidden Road", "TRK778899")
TODAY = datetime.now(UTC).date()
PRICE = re.compile(r"(?<![\w-])349(?![\w-])")


def _leaked(text):
    """Returns the forbidden words found in text; the price counts only as a whole word, so an order number such as LUMO-23490 is not a leak."""
    text = text.lower()
    return [w for w in LEAKS if w.lower() in text] + (["349"] if PRICE.search(text) else [])


def _long(d: date) -> str:
    """Formats a date the way a reply must write it, built here without the code under test."""
    return f"{d.day} {d:%B %Y}"


def _set(key, value):
    """Sets one app setting, inserting the row when it is missing."""
    if db.query("SELECT 1 AS x FROM app_settings WHERE setting_key=?", (key,)):
        db.execute("UPDATE app_settings SET setting_value=? WHERE setting_key=?", (value, key))
    else:
        db.execute("INSERT app_settings (setting_key, setting_value, updated_by) VALUES (?,?,'test')", (key, value))


@pytest.fixture
def world(test_users, monkeypatch):
    """Switches auto-reply, live chat and the warranty lookup on, adds a second customer, and puts everything back afterwards."""
    a = test_users["customer"]
    db.execute("DELETE FROM users WHERE username='zz_warranty_other'")
    b = db.execute("INSERT users (username, display_name, password_hash, role, email) VALUES ('zz_warranty_other','Other',?,'customer','zz_warranty_other@example.com')",
                   (auth.hash_password("longenough1"),))
    db.execute("UPDATE users SET email=? WHERE id=?", (EMAIL, a["id"]))
    db.execute("DELETE FROM orders WHERE customer_id=?", (a["id"],))
    _set("auto_reply_enabled", "1")
    _set(KEY, "1")
    _set(live_chat.SETTING_KEY, "1")
    live_chat._busy.clear()

    def order(cid, status="delivered", days_ago=30, estimated="2027-01-05", delivered=True):
        """Adds an order with a secret address; a delivered one was delivered `days_ago` days before now. Returns its number."""
        when = (datetime.now(UTC) - timedelta(days=days_ago)).replace(tzinfo=None) if delivered else None
        oid = db.execute("INSERT orders (customer_id, items, total, status, carrier, tracking_number, shipping_address, estimated_delivery, delivered_at) "
                         "VALUES (?, 'Lumo Glasses (clear lenses)', 349, ?, 'DHL', 'TRK778899', ?, ?, ?)", (cid, status, SECRET_ADDRESS, estimated, when))
        return db.query("SELECT order_number FROM orders WHERE id=?", (oid,))[0]["order_number"]

    def ticket(make_ticket, subject="Is my glasses still under warranty?", body="When does my warranty end?", cid=a["id"], **over):
        """Creates a ticket owned by a customer that passes every cheap check, with column overrides."""
        tid = make_ticket(subject, body, EMAIL)
        cols = {**READY, "customer_user_id": cid, **over}
        db.execute(f"UPDATE tickets SET {', '.join(f'{k}=?' for k in cols)} WHERE id=?", (*cols.values(), tid))
        return tid
    yield {"a": a, "b": b, "order": order, "ticket": ticket, "client": signed_in_client(a)}
    live_chat._busy.clear()
    db.execute("DELETE FROM chat_sessions WHERE customer_user_id=?", (a["id"],))
    for t in db.query("SELECT id FROM tickets WHERE customer_user_id=?", (a["id"],)):
        db.execute("DELETE FROM replies WHERE ticket_id=?", (t["id"],))
    db.execute("DELETE FROM app_settings WHERE setting_key IN (?, ?)", (KEY, live_chat.SETTING_KEY))
    db.execute("UPDATE app_settings SET setting_value='0' WHERE setting_key='auto_reply_enabled'")
    db.execute("DELETE FROM orders WHERE customer_id IN (?, ?)", (a["id"], b))
    db.execute("DELETE FROM users WHERE id=?", (b,))
    db.execute("UPDATE users SET email=NULL WHERE id=?", (a["id"],))


def _no_ai(monkeypatch):
    """Installs a fake client with nothing scripted, so any AI call fails the test, and returns it."""
    fake = FakeClient()
    monkeypatch.setattr(llm_client, "client", fake)
    return fake


def _row(tid):
    """Reads one ticket row."""
    return db.query("SELECT * FROM tickets WHERE id=?", (tid,))[0]


def _checks(tid):
    """Returns the stored check rows of a ticket."""
    return json.loads(_row(tid)["auto_reply_checks"])


def _decide(tid):
    """Runs the automatic reply decision for a ticket and returns the stored row."""
    from app import auto_reply
    auto_reply.consider(tid)
    return _row(tid)


# ------------------------------------------------------------------ the date math (no database)
@pytest.mark.parametrize("delivered, until", [
    ("2027-01-02T10:00:00Z", date(2028, 1, 2)),
    ("2027-12-31T23:59:00Z", date(2028, 12, 31)),
    ("2028-02-29T09:00:00Z", date(2029, 2, 28)),   # no 29 February next year: the last day of February
    ("2027-03-01", date(2028, 3, 1)),
])
def test_the_warranty_ends_one_year_after_the_delivery_date(delivered, until):
    """The end date is the delivery date plus one year, whatever the time of day; a leap day ends on 28 February."""
    assert warranty_reply.warranty_until(delivered) == until


def test_the_lookup_is_off_by_default_even_in_development(world, monkeypatch):
    """With no stored row the warranty switch is off while another action is on in development; the row decides once the lead writes it."""
    monkeypatch.setattr(config, "ENV", "development")
    db.execute("DELETE FROM app_settings WHERE setting_key=?", (KEY,))
    assert action_settings.is_enabled("warranty_lookup") is False and action_settings.is_enabled("order_status") is True
    _set(KEY, "1")
    assert action_settings.is_enabled("warranty_lookup") is True


# ------------------------------------------------------------------ the ticket path
def test_a_delivered_order_gets_the_fixed_reply_with_both_dates_and_no_ai_call(world, make_ticket, monkeypatch):
    """Eligible with no AI call: the reply names the order, the delivery date and the date a year later, then the footer."""
    fake = _no_ai(monkeypatch)
    number = world["order"](world["a"]["id"], days_ago=30)
    delivered = TODAY - timedelta(days=30)
    r = _decide(world["ticket"](make_ticket))
    assert r["auto_reply_state"] == "eligible" and fake.calls == []
    assert r["auto_reply_text"] == (f"Your Lumo glasses from order {number} were delivered on {_long(delivered)}; the 1-year limited warranty covers "
                                    f"manufacturing faults until {_long(delivered.replace(year=delivered.year + 1))}.\n\n{config.AUTO_REPLY_FOOTER}")
    assert r["auto_reply_prompt"] == "fixed:warranty_lookup_reply" and r["auto_reply_model"] is None and r["auto_reply_sources"] == "[]"
    assert [c["key"] for c in _checks(r["id"]) if c["key"].startswith("warranty")] == ["warranty", "warranty_period"] and all(c["passed"] for c in _checks(r["id"]))


def test_the_reply_has_no_internal_information_and_no_address_or_price(world, make_ticket, monkeypatch):
    """Nothing but the order number and the two dates: no address, price, tracking number, confidence, reviewer or AI vendor name."""
    _no_ai(monkeypatch)
    world["order"](world["a"]["id"])
    text = _decide(world["ticket"](make_ticket))["auto_reply_text"].lower()
    assert not _leaked(text)


def test_an_order_not_delivered_yet_says_the_warranty_starts_on_delivery(world, make_ticket, monkeypatch):
    """Shipped with an expected date: starts on delivery, expected that day; with no date or when delayed, no date is promised."""
    _no_ai(monkeypatch)
    number = world["order"](world["a"]["id"], status="shipped", delivered=False, estimated="2099-01-05")
    r = _decide(world["ticket"](make_ticket))
    assert f"Your Lumo glasses from order {number} have not been delivered yet. The 1-year limited warranty starts on delivery (expected 5 January 2099)." in r["auto_reply_text"]
    db.execute("DELETE FROM orders WHERE customer_id=?", (world["a"]["id"],))
    n2 = world["order"](world["a"]["id"], status="delayed", delivered=False)
    r2 = _decide(world["ticket"](make_ticket))
    assert f"order {n2} have not been delivered yet. The 1-year limited warranty starts on delivery." in r2["auto_reply_text"] and "expected" not in r2["auto_reply_text"].lower()


def test_several_orders_are_each_listed_and_a_named_order_alone_is_answered(world, make_ticket, monkeypatch):
    """No order named: every order of the customer is listed. One named: only that one."""
    _no_ai(monkeypatch)
    n1 = world["order"](world["a"]["id"], days_ago=40)
    n2 = world["order"](world["a"]["id"], status="packed", delivered=False)
    text = _decide(world["ticket"](make_ticket))["auto_reply_text"]
    assert "Here is the warranty for each of your orders:" in text and f"- Your Lumo glasses from order {n1} were delivered" in text and f"- Your Lumo glasses from order {n2} have not been delivered yet" in text
    named = _decide(world["ticket"](make_ticket, body=f"Is order {n1} under warranty?"))["auto_reply_text"]
    assert n1 in named and n2 not in named and "Here is the warranty" not in named


def test_no_order_goes_to_a_person_and_says_why(world, make_ticket, monkeypatch):
    """An account with no order is blocked with the reason in words; nothing is sent."""
    fake = _no_ai(monkeypatch)
    r = _decide(world["ticket"](make_ticket))
    assert r["auto_reply_state"] == "blocked" and r["auto_reply_reason"] == "Not sent automatically: the account has no order" and fake.calls == [] and r["auto_reply_text"] is None


def test_only_the_customers_own_orders_are_read(world, make_ticket, monkeypatch):
    """Another customer's order number named in the ticket is "not found" (blocked, and none of it appears); their orders never appear in a list."""
    _no_ai(monkeypatch)
    other = world["order"](world["b"])
    mine = world["order"](world["a"]["id"])
    r = _decide(world["ticket"](make_ticket, body=f"Is order {other} under warranty?"))
    assert r["auto_reply_state"] == "blocked" and "was not found for this customer" in r["auto_reply_reason"]
    assert (r["auto_reply_text"] or "") == ""
    listed = _decide(world["ticket"](make_ticket))["auto_reply_text"]
    assert mine in listed and other not in listed
    by_b = _decide(world["ticket"](make_ticket, cid=world["b"]))["auto_reply_text"]
    assert other in by_b and mine not in by_b


@pytest.mark.parametrize("status, word", [("lost", "lost in transit"), ("returned", "returned")])
def test_a_lost_or_returned_order_goes_to_a_person(world, make_ticket, monkeypatch, status, word):
    """These orders are never answered by the fixed reply."""
    _no_ai(monkeypatch)
    world["order"](world["a"]["id"], status=status, delivered=False)
    r = _decide(world["ticket"](make_ticket))
    assert r["auto_reply_state"] == "blocked" and word in r["auto_reply_reason"] and "so a person handles it" in r["auto_reply_reason"]


def test_an_ended_warranty_goes_to_a_person(world, make_ticket, monkeypatch):
    """A warranty that ended a day ago is not announced by the fixed reply: a person replies."""
    _no_ai(monkeypatch)
    world["order"](world["a"]["id"], days_ago=366)
    r = _decide(world["ticket"](make_ticket))
    assert r["auto_reply_state"] == "blocked" and "has ended, so a person replies" in r["auto_reply_reason"]
    db.execute("DELETE FROM orders WHERE customer_id=?", (world["a"]["id"],))
    world["order"](world["a"]["id"], days_ago=364)
    assert _decide(world["ticket"](make_ticket))["auto_reply_state"] == "eligible"


def test_too_many_orders_go_to_a_person(world, make_ticket, monkeypatch):
    """More than five orders are not listed in a reply."""
    _no_ai(monkeypatch)
    for _ in range(warranty_reply.MAX_ORDERS + 1):
        world["order"](world["a"]["id"])
    assert "more than 5 orders" in _decide(world["ticket"](make_ticket))["auto_reply_reason"]


def test_damage_words_add_the_person_looks_at_it_sentence(world, make_ticket, monkeypatch):
    """A message about water or a drop still gets the dates, plus the warranty article's sentence that a person looks at damage."""
    _no_ai(monkeypatch)
    world["order"](world["a"]["id"])
    plain = _decide(world["ticket"](make_ticket))["auto_reply_text"]
    wet = _decide(world["ticket"](make_ticket, body="I dropped them in water, is my warranty still valid?"))["auto_reply_text"]
    assert warranty_reply.DAMAGE_NOTE not in plain and warranty_reply.DAMAGE_NOTE in wet
    assert "Damage from drops or from water is a different case from a fault. Tell us what happened and a person will look at it." in wet


def test_with_the_switch_off_a_warranty_ticket_is_handled_as_before(world, make_ticket, monkeypatch):
    """Switch off: no fixed reply, no lookup row and no AI call; a needs_action ticket is blocked as it always was."""
    fake = _no_ai(monkeypatch)
    world["order"](world["a"]["id"])
    _set(KEY, "0")
    r = _decide(world["ticket"](make_ticket))
    assert r["auto_reply_state"] == "blocked" and r["auto_reply_reason"] == "Not sent automatically: the AI did not read it as a plain question" and fake.calls == []
    assert db.query("SELECT COUNT(*) AS n FROM audit_log WHERE ticket_id=? AND action='warranty_lookup'", (r["id"],))[0]["n"] == 0


def test_a_lookup_is_audited_with_the_orders_and_no_address(world, make_ticket, monkeypatch):
    """The audit log holds a warranty_lookup row naming the orders and an eligible row that says nothing was changed."""
    _no_ai(monkeypatch)
    number = world["order"](world["a"]["id"])
    tid = world["ticket"](make_ticket)
    _decide(tid)
    rows = db.query("SELECT action, detail, outcome FROM audit_log WHERE ticket_id=? ORDER BY id", (tid,))
    look = [r for r in rows if r["action"] == "warranty_lookup"]
    assert len(look) == 2 and number in look[1]["detail"] and "Warranty looked up: 1 order(s)" in look[1]["outcome"]
    assert any(r["action"] == "auto_reply_eligible" and "nothing is changed" in r["outcome"] for r in rows)
    assert SECRET_ADDRESS not in json.dumps(rows, default=str)


def test_the_lookup_changes_no_order(world, make_ticket, monkeypatch):
    """Orders are exactly as they were after a lookup: status, dates and address."""
    _no_ai(monkeypatch)
    world["order"](world["a"]["id"])
    before = db.query("SELECT * FROM orders WHERE customer_id=?", (world["a"]["id"],))
    _decide(world["ticket"](make_ticket))
    assert db.query("SELECT * FROM orders WHERE customer_id=?", (world["a"]["id"],)) == before


# ------------------------------------------------------------------ the live chat path
def _classify(**over):
    """Builds the chat classifier's answer for a calm English warranty question; `over` changes fields."""
    fields = {"category": "shipping", "priority": "low", "sentiment": "neutral", "intent": "needs_action", "intent_confidence": 0.95,
              "action_intent": "warranty_lookup", "is_english": True, "injection_suspected": False, **over}
    return message(tool_use(chat_pipeline.TOOL_NAME, fields), stop_reason="tool_use")


def _chat(monkeypatch, *items):
    """Installs a scripted fake client for the chat and returns it."""
    fake = FakeClient(*items)
    monkeypatch.setattr(llm_client, "client", fake)
    return fake


def _say(world, body):
    """Posts one chat message as the test customer and returns the response body."""
    r = world["client"].post(MSG, json={"message": body})
    assert r.status_code == 200
    return r.json()


def test_the_chat_answers_a_warranty_question_from_the_own_order_with_one_ai_call(world, monkeypatch):
    """One AI call (the classifier), the same fixed sentence as the ticket reply, no AI label, not counted as an AI answer, nothing internal."""
    number = world["order"](world["a"]["id"], days_ago=10)
    fake = _chat(monkeypatch, _classify())
    body = _say(world, "Is my glasses still under warranty?")
    delivered = TODAY - timedelta(days=10)
    expected = (f"Your Lumo glasses from order {number} were delivered on {_long(delivered)}; the 1-year limited warranty covers "
                f"manufacturing faults until {_long(delivered.replace(year=delivered.year + 1))}.")
    assert len(fake.calls) == 1 and body["answered"] is False and body["label"] is None and body["offer_handoff"] is False
    assert [m["body"] for m in body["messages"]][1] == expected and body["messages"][1]["role"] == "system"
    assert not _leaked(json.dumps(body))
    assert live_chat._answers_today(world["a"]["id"]) == 0
    staff = db.query("SELECT outcome FROM chat_messages WHERE session_id=? AND role='system'", (body["session_id"],))[0]["outcome"]
    assert staff == "warranty_lookup: 1 order(s)"
    assert db.query("SELECT COUNT(*) AS n FROM audit_log WHERE action='warranty_lookup' AND actor='live_chat'")[0]["n"] >= 1


def test_the_chat_without_an_order_offers_the_team(world, monkeypatch):
    """No order on the account: the fixed message and the Talk to our team offer; the reason stays with the team."""
    _chat(monkeypatch, _classify())
    body = _say(world, "When does my warranty end?")
    assert body["offer_handoff"] is True and body["messages"][1]["body"] == warranty_reply.NO_ORDER_CHAT
    assert "account has no order" in db.query("SELECT outcome FROM chat_messages WHERE session_id=? AND role='system'", (body["session_id"],))[0]["outcome"]
    assert "no order" not in json.dumps(body["messages"]).lower().replace("couldn't find an order", "")


def test_the_chat_never_reads_another_customers_order(world, monkeypatch):
    """Naming someone else's order number gives the plain hand-over message and none of their data."""
    other = world["order"](world["b"])
    _chat(monkeypatch, _classify())
    body = _say(world, f"Is order {other} still under warranty?")
    assert body["offer_handoff"] is True and body["messages"][1]["body"] == chat_pipeline.HANDOFF and other not in body["messages"][1]["body"]


def test_the_chat_adds_the_damage_sentence_and_hands_over_an_ended_warranty(world, monkeypatch):
    """Water damage: the dates plus the person-looks-at-it sentence. An ended warranty: the plain hand-over."""
    world["order"](world["a"]["id"], days_ago=10)
    _chat(monkeypatch, _classify())
    assert warranty_reply.DAMAGE_NOTE in _say(world, "I spilled water on them, is my warranty still valid?")["messages"][1]["body"]
    db.execute("DELETE FROM orders WHERE customer_id=?", (world["a"]["id"],))
    world["order"](world["a"]["id"], days_ago=500)
    _chat(monkeypatch, _classify())
    ended = _say(world, "When does my warranty end?")
    assert ended["offer_handoff"] is True and ended["messages"][1]["body"] == chat_pipeline.HANDOFF


def test_in_the_chat_the_switch_off_and_the_master_switch_are_respected(world, monkeypatch):
    """Warranty switch off: not answered from the order (the normal rules apply, a needs_action message goes to a person). Auto-reply off: no AI call at all."""
    world["order"](world["a"]["id"])
    _set(KEY, "0")
    _chat(monkeypatch, _classify())
    off = _say(world, "Is my glasses still under warranty?")
    assert off["offer_handoff"] is True and off["messages"][1]["body"] == chat_pipeline.HANDOFF
    _set(KEY, "1")
    _set("auto_reply_enabled", "0")
    fake = _chat(monkeypatch)
    assert _say(world, "Is my glasses still under warranty?")["offer_handoff"] is True and fake.calls == []


def test_a_low_confidence_or_upset_chat_message_is_not_answered_from_the_order(world, monkeypatch):
    """Under the confidence bar, negative sentiment or a non-English message all fall back to the normal checks and a person."""
    world["order"](world["a"]["id"])
    for over in ({"intent_confidence": 0.5}, {"sentiment": "negative"}, {"is_english": False}):
        _chat(monkeypatch, _classify(**over))
        body = _say(world, "Is my glasses still under warranty?")
        assert body["offer_handoff"] is True and "warranty" not in body["messages"][1]["body"].lower()


# ------------------------------------------------------------------ the Orders page, the triage field, the switch and the migration
def test_the_orders_api_shows_warranty_until_on_delivered_orders_only(world):
    """A delivered order carries its last warranty day; an order on its way carries none; another customer's orders never appear."""
    n1 = world["order"](world["a"]["id"], days_ago=20)
    n2 = world["order"](world["a"]["id"], status="shipped", delivered=False)
    world["order"](world["b"])
    rows = {o["order_number"]: o for o in world["client"].get("/api/portal/orders").json()}
    delivered = TODAY - timedelta(days=20)
    assert set(rows) == {n1, n2} and rows[n1]["warranty_until"] == delivered.replace(year=delivered.year + 1).isoformat() and rows[n2]["warranty_until"] is None
    assert SECRET_ADDRESS not in json.dumps(rows)


def test_the_orders_page_line_does_not_depend_on_the_switch(world):
    """The Warranty until line is a plain read of the customer's own order, shown even with the lookup switched off."""
    world["order"](world["a"]["id"])
    _set(KEY, "0")
    assert world["client"].get("/api/portal/orders").json()[0]["warranty_until"]


def test_triage_stores_the_new_action_intent_and_the_prompts_name_it(world, make_ticket):
    """The triage answer may carry warranty_lookup (the database accepts it); triage v9 and chat classify v2 describe it."""
    from app.prompts import render
    assert "warranty_lookup" in agent.TRIAGE_TOOL["input_schema"]["properties"]["action_intent"]["enum"]
    tid = make_ticket("Warranty", "Is it under warranty?", EMAIL)
    answer = {"category": "other", "priority": "low", "sentiment": "neutral", "summary": "s", "similar_ticket_id": None, "assignee": None, "reason": "r",
              "intent": "needs_action", "intent_confidence": 0.9, "action_intent": "warranty_lookup", "is_english": True, "injection_suspected": False}
    agent.apply_triage(tid, [tool_use("record_triage", answer)], "v9")
    assert _row(tid)["action_intent"] == "warranty_lookup"
    triage, tv = render("triage", roster="", history="", ticket="")
    chat, cv = render("chat_classify", history="", message="")
    assert tv == "v9" and cv == "v2" and "warranty_lookup" in triage and "warranty_lookup" in chat


def test_the_database_accepts_the_new_intent_and_nothing_else_new(world, make_ticket):
    """Migration 026 widened the check constraint by exactly one value."""
    tid = make_ticket("Warranty", "x", EMAIL)
    db.execute("UPDATE tickets SET action_intent='warranty_lookup' WHERE id=?", (tid,))
    with pytest.raises(Exception, match="CK_tickets_action_intent"):
        db.execute("UPDATE tickets SET action_intent='refund_me' WHERE id=?", (tid,))


def test_the_lead_sees_the_switch_off_and_can_turn_it_on_with_an_audit_row(world, lead_api):
    """GET lists the warranty switch as off with no row; PUT turns it on as the lead and audits the old and new value."""
    db.execute("DELETE FROM app_settings WHERE setting_key=?", (KEY,))
    got = lead_api.get("/api/settings/actions").json()["warranty_lookup"]
    assert got == {"title": "Warranty lookup", "enabled": False}
    assert lead_api.put("/api/settings/actions/warranty_lookup", json={"enabled": True}).json()["warranty_lookup"]["enabled"] is True
    row = db.query("SELECT TOP 1 detail FROM audit_log WHERE action='settings_changed' ORDER BY id DESC")[0]["detail"]
    assert row == f"{KEY}: off -> on"
