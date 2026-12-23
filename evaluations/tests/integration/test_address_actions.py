"""BR-27 step A4: changing the delivery address of an order that has not shipped. Only the customer, with their password, changes it."""
import json
import threading

import pytest

from app import address_actions, auto_reply, db
from helpers import TEST_PASSWORD, FakeClient, message, signed_in_client, text
from llm import client as llm_client

OLD = "ZZ-OLD-ADDRESS 1 Old Road, Oldtown, 11111, Oldland"
NEW = {"line1": "ZZ-NEW-ADDRESS 22 New Street", "line2": "Flat 3", "city": "Newtown", "postcode": "NW1 2AB", "country": "Newland", "password": TEST_PASSWORD}
NEW_TEXT = "ZZ-NEW-ADDRESS 22 New Street, Flat 3, Newtown, NW1 2AB, Newland"
EMAIL = "zz_addr_a@example.com"
READY = {"created_via": "portal", "status": "triaged", "category": "shipping", "priority": "low", "sentiment": "neutral",
         "intent": "needs_action", "intent_confidence": 0.93, "action_intent": "address_change", "is_english": 1, "injection_suspected": 0}


@pytest.fixture
def world(test_users):
    """Customer A (the test customer, with an email) and customer B; helpers to add orders and tickets; everything removed afterwards."""
    from app.auth import hash_password
    a = test_users["customer"]["id"]
    db.execute("DELETE FROM users WHERE username='zz_addr_b'")
    db.execute("UPDATE users SET email=? WHERE id=?", (EMAIL, a))
    db.execute("DELETE FROM orders WHERE customer_id=?", (a,))
    db.execute("UPDATE app_settings SET setting_value='1' WHERE setting_key='auto_reply_enabled'")
    b = db.execute("INSERT users (username, display_name, password_hash, role, email) VALUES ('zz_addr_b','Addr B',?,'customer','zz_addr_b@example.com')",
                   (hash_password("longenough1"),))

    def order(cid=a, status="packed"):
        """Adds an order with the old address and returns its number."""
        oid = db.execute("INSERT orders (customer_id, items, total, status, shipping_address, estimated_delivery) VALUES (?, 'Lumo Glasses', 349, ?, ?, '2027-01-05')",
                         (cid, status, OLD))
        return db.query("SELECT order_number FROM orders WHERE id=?", (oid,))[0]["order_number"]

    def ticket(make_ticket, body="Please change the delivery address", cid=a, **over):
        """Creates a ticket of a customer that passes every cheap check, with column overrides."""
        tid = make_ticket("Change my address", body, EMAIL)
        cols = {**READY, "customer_user_id": cid, **over}
        db.execute(f"UPDATE tickets SET {', '.join(f'{k}=?' for k in cols)} WHERE id=?", (*cols.values(), tid))
        return tid
    yield {"a": a, "b": b, "order": order, "ticket": ticket}
    db.execute("DELETE FROM pending_actions WHERE customer_id IN (?,?)", (a, b))
    db.execute("DELETE FROM orders WHERE customer_id IN (?,?)", (a, b))
    db.execute("DELETE FROM users WHERE id=?", (b,))
    db.execute("UPDATE users SET email=NULL WHERE id=?", (a,))
    db.execute("DELETE FROM outbox WHERE kind <> 'reply'")
    db.execute("UPDATE app_settings SET setting_value='0' WHERE setting_key='auto_reply_enabled'")
    db.execute("DELETE FROM app_settings WHERE setting_key='action_address_change_enabled'")
    db.execute("DELETE FROM login_attempts WHERE username LIKE 'addrpw:%'")


def _addr(number):
    """Reads the stored address and previous address of an order, straight from the table."""
    r = db.query("SELECT shipping_address, previous_shipping_address FROM orders WHERE order_number=?", (number,))[0]
    return r["shipping_address"], r["previous_shipping_address"]


def _row(tid):
    """Reads one ticket row."""
    return db.query("SELECT * FROM tickets WHERE id=?", (tid,))[0]


def _no_ai(monkeypatch):
    """Installs a fake client with no answers and returns it, so any AI call is visible and fails."""
    client = FakeClient(message(text("unused"), stop_reason="end_turn"))
    monkeypatch.setattr(llm_client, "client", client)
    return client


def _offer(world, make_ticket, status="packed", who="a"):
    """Creates an order, a ticket whose reply was sent and an offer on it; returns (ticket id, action id, order number)."""
    cid = world["a"] if who == "a" else world["b"]
    number = world["order"](cid, status)
    tid = world["ticket"](make_ticket, cid=cid, auto_reply_state="sent", status="waiting_customer")
    return tid, address_actions.propose(tid, cid, number), number


# ------------------------------------------------------------------ the AI side
def test_a_packed_order_gets_a_fixed_reply_and_an_offer_without_an_ai_call_or_an_address(world, make_ticket, monkeypatch):
    """Eligible with no AI call; the reply names the order, tells the customer to use the form, and the offer holds only the order number."""
    fake = _no_ai(monkeypatch)
    number = world["order"]()
    tid = world["ticket"](make_ticket, body=f"Please change the delivery address of {number}")
    auto_reply.consider(tid)
    row = _row(tid)
    assert row["auto_reply_state"] == "eligible" and fake.calls == [] and row["auto_reply_model"] is None
    assert number in row["auto_reply_text"] and "don't write it in this ticket" in row["auto_reply_text"] and "password" in row["auto_reply_text"]
    assert OLD not in row["auto_reply_text"] and "ZZ-OLD" not in row["auto_reply_checks"]
    a = db.query("SELECT * FROM pending_actions WHERE ticket_id=?", (tid,))[0]
    assert a["kind"] == "change_address" and a["status"] == "proposed" and json.loads(a["params"]) == {"order_number": number}
    assert "ZZ-OLD" not in json.dumps(db.query("SELECT detail, outcome FROM audit_log WHERE ticket_id=?", (tid,)), default=str)


@pytest.mark.parametrize("status", ["shipped", "out_for_delivery", "delivered", "delayed", "lost", "returned"])
def test_an_order_that_has_shipped_goes_to_a_person(status, world, make_ticket, monkeypatch):
    """After shipping (or when delayed, lost or returned) the change is never offered; a person handles it."""
    _no_ai(monkeypatch)
    world["order"](status=status)
    tid = world["ticket"](make_ticket)
    auto_reply.consider(tid)
    row = _row(tid)
    assert row["auto_reply_state"] == "blocked" and not db.query("SELECT 1 AS x FROM pending_actions WHERE ticket_id=?", (tid,))


def test_several_orders_and_none_named_or_someone_elses_order_goes_to_a_person(world, make_ticket, monkeypatch):
    """Two orders and no number is ambiguous; a number belonging to another customer finds nothing and says so neutrally."""
    _no_ai(monkeypatch)
    world["order"]()
    world["order"]()
    t1 = world["ticket"](make_ticket)
    auto_reply.consider(t1)
    other = world["order"](world["b"])
    t2 = world["ticket"](make_ticket, body=f"Change the address of {other}")
    auto_reply.consider(t2)
    assert _row(t1)["auto_reply_state"] == "blocked" and _row(t2)["auto_reply_state"] == "blocked"
    assert not db.query("SELECT 1 AS x FROM pending_actions WHERE ticket_id IN (?,?)", (t1, t2))


def test_refund_wording_or_negative_sentiment_goes_to_a_person(world, make_ticket, monkeypatch):
    """The ordinary always-a-person checks still apply to an address request."""
    _no_ai(monkeypatch)
    world["order"]()
    t1 = world["ticket"](make_ticket, body="Change my address and refund me")
    t2 = world["ticket"](make_ticket, sentiment="negative")
    auto_reply.consider(t1)
    auto_reply.consider(t2)
    assert _row(t1)["auto_reply_state"] == "blocked" and _row(t2)["auto_reply_state"] == "blocked"


def test_the_switch_turns_off_only_the_ai_offer(world, make_ticket, monkeypatch, lead_api, customer_api):
    """Off: the ticket goes to a person and says why; the Orders-page form still works."""
    _no_ai(monkeypatch)
    assert lead_api.put("/api/settings/actions/address_change", json={"enabled": False}).status_code == 200
    number = world["order"]()
    tid = world["ticket"](make_ticket)
    auto_reply.consider(tid)
    row = _row(tid)
    assert row["auto_reply_state"] == "blocked" and "address change proposal is switched off" in row["auto_reply_checks"]
    assert customer_api.post(f"/api/portal/orders/{number}/address", json=NEW).status_code == 201


# ------------------------------------------------------------------ confirming an offer
def test_confirming_writes_the_address_to_the_order_only_after_the_password(world, make_ticket, customer_api):
    """A wrong password is a 403 and changes nothing; the right one changes the order, audits without the address, emails without the address."""
    tid, aid, number = _offer(world, make_ticket)
    bad = customer_api.post(f"/api/portal/address-actions/{aid}/confirm", json={**NEW, "password": "wrong-password"})
    assert bad.status_code == 403 and _addr(number)[0] == OLD
    r = customer_api.post(f"/api/portal/address-actions/{aid}/confirm", json=NEW)
    assert r.status_code == 200 and _addr(number) == (NEW_TEXT, OLD)
    assert "ZZ-NEW" not in r.text and "ZZ-OLD" not in r.text
    row = db.query("SELECT actor, detail, outcome FROM audit_log WHERE action='address_action_confirmed' ORDER BY id DESC")[0]
    assert row["actor"] == "zz_test_customer" and number in row["detail"] and "ZZ-" not in json.dumps(row)
    n = db.query("SELECT to_email, subject, body FROM outbox WHERE kind='address_notice'")[0]
    assert n["to_email"] == EMAIL and number in n["subject"] and "ZZ-" not in n["body"]
    assert db.query("SELECT status FROM pending_actions WHERE id=?", (aid,))[0]["status"] == "confirmed"
    failed = db.query("SELECT detail FROM audit_log WHERE action='address_password_failed'")
    assert failed and "ZZ-" not in failed[0]["detail"]


def test_wrong_passwords_lock_the_step_after_five_tries(world, make_ticket, customer_api):
    """Five wrong passwords lock only this step (429); the right password is refused until the window passes."""
    _tid, aid, number = _offer(world, make_ticket)
    for _ in range(5):
        assert customer_api.post(f"/api/portal/address-actions/{aid}/confirm", json={**NEW, "password": "nope-nope"}).status_code == 403
    assert customer_api.post(f"/api/portal/address-actions/{aid}/confirm", json=NEW).status_code == 429
    assert _addr(number)[0] == OLD


def test_another_customer_gets_404_and_nothing_changes(world, make_ticket, customer_api, test_users):
    """Customer B's offer cannot be confirmed, declined or undone by A, and its order is untouched."""
    _tid, aid, number = _offer(world, make_ticket, who="b")
    for path in ("confirm", "decline", "undo"):
        r = customer_api.post(f"/api/portal/address-actions/{aid}/{path}", json=NEW if path == "confirm" else None)
        assert r.status_code == 404
    assert _addr(number)[0] == OLD and customer_api.post(f"/api/portal/orders/{number}/address", json=NEW).status_code == 404


def test_an_offer_works_once_even_with_two_clicks_at_the_same_time(world, make_ticket, customer_api):
    """Two simultaneous confirms change the order once: one 200, the other a 409."""
    _tid, aid, number = _offer(world, make_ticket)
    codes = []

    def click():
        """Confirms the offer and records the status code."""
        codes.append(signed_in_client(db.query("SELECT * FROM users WHERE id=?", (world["a"],))[0]).post(f"/api/portal/address-actions/{aid}/confirm", json=NEW).status_code)
    threads = [threading.Thread(target=click) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(codes) == [200, 409] and _addr(number) == (NEW_TEXT, OLD)


def test_an_order_that_shipped_meanwhile_is_not_changed(world, make_ticket, customer_api):
    """If the order shipped after the offer, confirming does nothing and says so; the offer is spent, the address kept."""
    _tid, aid, number = _offer(world, make_ticket)
    db.execute("UPDATE orders SET status='shipped' WHERE order_number=?", (number,))
    r = customer_api.post(f"/api/portal/address-actions/{aid}/confirm", json=NEW)
    assert r.status_code == 409 and _addr(number) == (OLD, None)
    assert db.query("SELECT status FROM pending_actions WHERE id=?", (aid,))[0]["status"] == "expired"


def test_an_old_offer_is_expired_and_a_declined_one_is_final(world, make_ticket, customer_api):
    """Offers older than 7 days expire; declining leaves the order alone and cannot be confirmed afterwards."""
    _tid, aid, number = _offer(world, make_ticket)
    db.execute("UPDATE pending_actions SET proposed_at=DATEADD(DAY,-8,SYSUTCDATETIME()) WHERE id=?", (aid,))
    assert customer_api.post(f"/api/portal/address-actions/{aid}/confirm", json=NEW).status_code == 409
    _t2, aid2, number2 = _offer(world, make_ticket)
    assert customer_api.post(f"/api/portal/address-actions/{aid2}/decline").status_code == 200
    assert customer_api.post(f"/api/portal/address-actions/{aid2}/confirm", json=NEW).status_code == 409
    assert _addr(number)[0] == OLD and _addr(number2)[0] == OLD


@pytest.mark.parametrize("field,value", [("line1", ""), ("city", "  "), ("country", ""), ("line1", "x" * 101), ("postcode", "x" * 21),
                                          ("line1", "See https://evil.example/x"), ("city", "a<b>"), ("line2", "mail me@x.com"), ("line1", "bad\x00char")])
def test_bad_address_parts_are_refused_before_any_change(field, value, world, make_ticket, customer_api):
    """Missing, over-long or link/tag/control-character parts give a 422 and the order keeps its address."""
    _tid, aid, number = _offer(world, make_ticket)
    r = customer_api.post(f"/api/portal/address-actions/{aid}/confirm", json={**NEW, field: value})
    assert r.status_code == 422 and _addr(number)[0] == OLD


# ------------------------------------------------------------------ undo and limits
def test_undo_restores_the_previous_address_and_works_only_in_the_window(world, make_ticket, customer_api):
    """Undo within 24 hours puts the old address back; after the window, or twice, it is refused."""
    _tid, aid, number = _offer(world, make_ticket)
    customer_api.post(f"/api/portal/address-actions/{aid}/confirm", json=NEW)
    r = customer_api.post(f"/api/portal/address-actions/{aid}/undo")
    assert r.status_code == 200 and _addr(number) == (OLD, None) and "ZZ-" not in r.text
    assert customer_api.post(f"/api/portal/address-actions/{aid}/undo").status_code == 409
    s = customer_api.post(f"/api/portal/orders/{number}/address", json=NEW).json()["action"]["id"]
    db.execute("UPDATE pending_actions SET undo_until=DATEADD(HOUR,-1,SYSUTCDATETIME()) WHERE id=?", (s,))
    assert customer_api.post(f"/api/portal/address-actions/{s}/undo").status_code == 409 and _addr(number)[0] == NEW_TEXT


def test_undo_is_refused_once_the_order_has_shipped(world, make_ticket, customer_api):
    """Shipping closes the door: undo says contact support and the address stays as the customer set it."""
    _tid, aid, number = _offer(world, make_ticket)
    customer_api.post(f"/api/portal/address-actions/{aid}/confirm", json=NEW)
    db.execute("UPDATE orders SET status='shipped' WHERE order_number=?", (number,))
    assert customer_api.post(f"/api/portal/address-actions/{aid}/undo").status_code == 409 and _addr(number)[0] == NEW_TEXT
    assert db.query("SELECT status FROM pending_actions WHERE id=?", (aid,))[0]["status"] == "confirmed"


def test_an_order_may_be_changed_twice_only_and_a_customer_three_times_a_day(world, customer_api):
    """The third change of one order is a 409; the fourth change in a day (on other orders) is a 429."""
    n1 = world["order"]()
    for _ in range(2):
        assert customer_api.post(f"/api/portal/orders/{n1}/address", json=NEW).status_code == 201
    assert customer_api.post(f"/api/portal/orders/{n1}/address", json=NEW).status_code == 409
    n2 = world["order"]()
    assert customer_api.post(f"/api/portal/orders/{n2}/address", json=NEW).status_code == 201
    n3 = world["order"]()
    assert customer_api.post(f"/api/portal/orders/{n3}/address", json=NEW).status_code == 429


# ------------------------------------------------------------------ the Orders page
def test_the_orders_page_changes_only_the_customers_own_unshipped_order(world, customer_api):
    """Self-service works on a packed order, is refused on a shipped one and 404 on another customer's; the list never shows an address."""
    own, shipped, other = world["order"](), world["order"](status="shipped"), world["order"](world["b"])
    listing = customer_api.get("/api/portal/orders")
    flags = {o["order_number"]: o["can_change_address"] for o in listing.json()}
    assert flags == {own: True, shipped: False} and "ZZ-OLD" not in listing.text
    assert customer_api.post(f"/api/portal/orders/{shipped}/address", json=NEW).status_code == 409
    assert customer_api.post(f"/api/portal/orders/{other}/address", json=NEW).status_code == 404
    r = customer_api.post(f"/api/portal/orders/{own}/address", json=NEW)
    assert r.status_code == 201 and _addr(own) == (NEW_TEXT, OLD) and _addr(other)[0] == OLD
    undo = next(o for o in customer_api.get("/api/portal/orders").json() if o["order_number"] == own)["address_undo"]
    assert undo["id"] == r.json()["action"]["id"] and "ZZ-" not in customer_api.get("/api/portal/orders").text


def test_the_address_never_reaches_the_ops_api_the_audit_log_or_the_ticket(world, make_ticket, customer_api, api):
    """After a change neither address is in any ops response, any audit row, the customer's ticket page or the outbox."""
    tid, aid, number = _offer(world, make_ticket)
    customer_api.post(f"/api/portal/address-actions/{aid}/confirm", json=NEW)
    blob = json.dumps(db.query("SELECT * FROM audit_log"), default=str) + json.dumps(db.query("SELECT * FROM outbox"), default=str)
    blob += api.get(f"/api/tickets/{tid}").text + api.get("/api/tickets").text + customer_api.get(f"/api/portal/tickets/{tid}").text
    assert "ZZ-NEW" not in blob and "ZZ-OLD" not in blob


def test_the_ticket_card_appears_only_after_the_reply_was_sent(world, make_ticket, customer_api):
    """A held or unsent reply shows no card; once sent the card allows confirming, and after confirming it shows the undo deadline."""
    tid, aid, number = _offer(world, make_ticket)
    db.execute("UPDATE tickets SET auto_reply_state='held' WHERE id=?", (tid,))
    assert customer_api.get(f"/api/portal/tickets/{tid}").json()["address_card"] is None
    db.execute("UPDATE tickets SET auto_reply_state='sent' WHERE id=?", (tid,))
    card = customer_api.get(f"/api/portal/tickets/{tid}").json()["address_card"]
    assert card["status"] == "proposed" and card["can_confirm"] and card["order_number"] == number and "ZZ-" not in json.dumps(card)
    customer_api.post(f"/api/portal/address-actions/{aid}/confirm", json=NEW)
    card = customer_api.get(f"/api/portal/tickets/{tid}").json()["address_card"]
    assert card["status"] == "confirmed" and card["undo_until"] and not card["can_confirm"]


def test_ops_sees_the_offer_read_only_with_the_order_number_and_cannot_act(world, make_ticket, api):
    """The ops ticket shows the action and the order number but has no route to confirm it; customers' routes refuse ops users."""
    tid, aid, number = _offer(world, make_ticket)
    rows = api.get(f"/api/tickets/{tid}").json()["customer_actions"]
    assert rows[0]["kind"] == "change_address" and rows[0]["order"] == number
    assert api.post(f"/api/portal/address-actions/{aid}/confirm", json=NEW).status_code == 403


def test_confirming_on_a_waiting_ticket_solves_it_as_the_customer_but_the_orders_page_touches_no_ticket(world, make_ticket, customer_api):
    """The offer's ticket becomes resolved by the customer with an audit line in words; a self-service change has no ticket to solve."""
    tid, aid, number = _offer(world, make_ticket)
    other = world["ticket"](make_ticket, auto_reply_state="sent", status="waiting_customer")
    customer_api.post(f"/api/portal/address-actions/{aid}/confirm", json=NEW)
    assert db.query("SELECT status, resolved_by FROM tickets WHERE id=?", (tid,))[0] == {"status": "resolved", "resolved_by": "customer"}
    row = db.query("SELECT actor, outcome FROM audit_log WHERE action='ticket_solved_by_action' AND ticket_id=?", (tid,))[0]
    assert row["actor"] == "zz_test_customer" and row["outcome"] == "Solved: the customer confirmed the change"
    n2 = world["order"]()
    customer_api.post(f"/api/portal/orders/{n2}/address", json=NEW)
    assert db.query("SELECT status FROM tickets WHERE id=?", (other,))[0]["status"] == "waiting_customer"
