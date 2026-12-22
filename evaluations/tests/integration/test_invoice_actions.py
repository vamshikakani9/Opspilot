"""BR-27 step A5: resending a copy of an invoice. Only the customer's click sends it, and only to the email on their own account."""
import json
import threading

import pytest

from app import auto_reply, db, invoice_actions
from helpers import FakeClient, message, signed_in_client, text
from llm import client as llm_client

EMAIL = "zz_inv_a@example.com"
READY = {"created_via": "portal", "status": "triaged", "category": "billing", "priority": "low", "sentiment": "neutral",
         "intent": "needs_action", "intent_confidence": 0.93, "action_intent": "invoice_resend", "is_english": 1, "injection_suspected": 0}


@pytest.fixture
def world(test_users):
    """Customer A (the test customer, with an email) and customer B with an invoice of their own; helpers to add invoices and tickets; removed afterwards."""
    from app.auth import hash_password
    a = test_users["customer"]["id"]
    db.execute("DELETE FROM users WHERE username='zz_inv_b'")
    db.execute("UPDATE users SET email=? WHERE id=?", (EMAIL, a))
    db.execute("DELETE FROM invoices WHERE customer_id=?", (a,))
    db.execute("UPDATE app_settings SET setting_value='1' WHERE setting_key='auto_reply_enabled'")
    b = db.execute("INSERT users (username, display_name, password_hash, role, email) VALUES ('zz_inv_b','Inv B',?,'customer','zz_inv_b@example.com')",
                   (hash_password("longenough1"),))

    def invoice(cid=a, order=None, amount=349):
        """Adds an invoice and returns its number."""
        iid = db.execute("INSERT invoices (customer_id, order_number, description, amount) VALUES (?,?,'Lumo Glasses',?)", (cid, order, amount))
        return db.query("SELECT invoice_number FROM invoices WHERE id=?", (iid,))[0]["invoice_number"]

    def ticket(make_ticket, body="Please resend my invoice", cid=a, **over):
        """Creates a ticket of a customer that passes every cheap check, with column overrides."""
        tid = make_ticket("Invoice copy", body, "zz_inv_typed@example.com")
        cols = {**READY, "customer_user_id": cid, **over}
        db.execute(f"UPDATE tickets SET {', '.join(f'{k}=?' for k in cols)} WHERE id=?", (*cols.values(), tid))
        return tid
    yield {"a": a, "b": b, "invoice": invoice, "ticket": ticket}
    db.execute("DELETE FROM pending_actions WHERE customer_id IN (?,?)", (a, b))
    db.execute("DELETE FROM invoices WHERE customer_id IN (?,?)", (a, b))
    db.execute("DELETE FROM users WHERE id=?", (b,))
    db.execute("UPDATE users SET email=NULL WHERE id=?", (a,))
    db.execute("DELETE FROM outbox WHERE kind <> 'reply'")
    db.execute("UPDATE app_settings SET setting_value='0' WHERE setting_key='auto_reply_enabled'")
    db.execute("DELETE FROM app_settings WHERE setting_key='action_invoice_resend_enabled'")


def _row(tid):
    """Reads one ticket row."""
    return db.query("SELECT * FROM tickets WHERE id=?", (tid,))[0]


def _no_ai(monkeypatch):
    """Installs a fake client with no usable answers and returns it, so any AI call is visible."""
    client = FakeClient(message(text("unused"), stop_reason="end_turn"))
    monkeypatch.setattr(llm_client, "client", client)
    return client


def _copies():
    """Returns the invoice copy notices in the outbox."""
    return db.query("SELECT to_email, subject, body, kind FROM outbox WHERE kind='invoice_copy'")


def _offer(world, make_ticket, who="a", number=None):
    """Creates an invoice, a ticket whose reply was sent and an offer on it; returns (ticket id, action id, invoice number)."""
    cid = world["a"] if who == "a" else world["b"]
    number = number or world["invoice"](cid)
    tid = world["ticket"](make_ticket, cid=cid, auto_reply_state="sent", status="waiting_customer")
    return tid, invoice_actions.propose(tid, cid, number), number


# ------------------------------------------------------------------ the AI side
@pytest.mark.parametrize("how", ["number", "order", "only"])
def test_the_invoice_is_found_by_number_by_order_or_as_the_only_one_and_gets_a_fixed_reply(how, world, make_ticket, monkeypatch):
    """Eligible with no AI call; the offer holds only the invoice number; the reply says the copy goes to the account email after the customer confirms."""
    fake = _no_ai(monkeypatch)
    number = world["invoice"](order="LUMO-20111" if how == "order" else None)
    if how == "order":
        world["invoice"]()
    body = {"number": f"Please resend {number}", "order": "Please resend the invoice for LUMO-20111", "only": "Please resend my invoice"}[how]
    if how == "number":
        world["invoice"]()
    tid = world["ticket"](make_ticket, body=body)
    auto_reply.consider(tid)
    row = _row(tid)
    assert row["auto_reply_state"] == "eligible" and fake.calls == [] and row["auto_reply_model"] is None
    assert number in row["auto_reply_text"] and "only ever goes to the email on your account" in row["auto_reply_text"]
    a = db.query("SELECT * FROM pending_actions WHERE ticket_id=?", (tid,))[0]
    assert a["kind"] == "resend_invoice" and a["status"] == "proposed" and json.loads(a["params"]) == {"invoice_number": number}
    assert _copies() == []


@pytest.mark.parametrize("body", ["The invoice has the wrong amount, resend it", "I need a VAT invoice", "Resend my invoice, I paid twice",
                                  "Please change the company name on my invoice", "Resend it and refund me"])
def test_questions_about_the_invoice_itself_or_money_go_to_a_person(body, world, make_ticket, monkeypatch):
    """Amount, tax, details, payment and refund wording mean a person looks at it; no offer is made."""
    _no_ai(monkeypatch)
    world["invoice"]()
    tid = world["ticket"](make_ticket, body=body)
    auto_reply.consider(tid)
    assert _row(tid)["auto_reply_state"] == "blocked" and not db.query("SELECT 1 AS x FROM pending_actions WHERE ticket_id=?", (tid,))


def test_several_invoices_and_none_named_or_someone_elses_or_no_email_goes_to_a_person(world, make_ticket, monkeypatch):
    """Ambiguity, a number from another customer (indistinguishable from unknown) and an account without email are all handled by a person."""
    _no_ai(monkeypatch)
    world["invoice"]()
    world["invoice"]()
    t1 = world["ticket"](make_ticket)
    other = world["invoice"](world["b"])
    t2 = world["ticket"](make_ticket, body=f"Please resend {other}")
    auto_reply.consider(t1)
    auto_reply.consider(t2)
    db.execute("DELETE FROM invoices WHERE customer_id=? AND invoice_number<>?", (world["a"], db.query("SELECT TOP 1 invoice_number FROM invoices WHERE customer_id=?", (world["a"],))[0]["invoice_number"]))
    db.execute("UPDATE users SET email=NULL WHERE id=?", (world["a"],))
    t3 = world["ticket"](make_ticket)
    auto_reply.consider(t3)
    assert [_row(t)["auto_reply_state"] for t in (t1, t2, t3)] == ["blocked"] * 3
    assert other not in json.dumps([_row(t2)["auto_reply_checks"], _row(t2)["auto_reply_reason"]])
    assert not db.query("SELECT 1 AS x FROM pending_actions WHERE ticket_id IN (?,?,?)", (t1, t2, t3))


def test_the_switch_turns_off_only_the_ai_offer(world, make_ticket, monkeypatch, lead_api, customer_api):
    """Off: the ticket goes to a person and says why; the Account-page button still works."""
    _no_ai(monkeypatch)
    assert lead_api.put("/api/settings/actions/invoice_resend", json={"enabled": False}).status_code == 200
    number = world["invoice"]()
    tid = world["ticket"](make_ticket)
    auto_reply.consider(tid)
    row = _row(tid)
    assert row["auto_reply_state"] == "blocked" and "invoice resend proposal is switched off" in row["auto_reply_checks"]
    assert customer_api.post(f"/api/portal/invoices/{number}/send").status_code == 201


# ------------------------------------------------------------------ confirming
def test_confirming_sends_the_copy_to_the_account_email_only_and_is_audited(world, make_ticket, customer_api):
    """The copy goes to the account email (not the address typed on the ticket), has the invoice facts, is audited with the customer's name, and the answer masks the email."""
    tid, aid, number = _offer(world, make_ticket)
    r = customer_api.post(f"/api/portal/invoice-actions/{aid}/confirm")
    assert r.status_code == 200 and "z***@example.com" in r.json()["message"] and EMAIL not in r.text
    (n,) = _copies()
    assert n["to_email"] == EMAIL and number in n["subject"] and "Amount: $349.00" in n["body"] and "zz_inv_typed" not in json.dumps(n)
    row = db.query("SELECT actor, detail FROM audit_log WHERE action='invoice_resent' ORDER BY id DESC")[0]
    assert row["actor"] == "zz_test_customer" and number in row["detail"]
    assert db.query("SELECT status FROM pending_actions WHERE id=?", (aid,))[0]["status"] == "confirmed"
    assert customer_api.post(f"/api/portal/invoice-actions/{aid}/confirm").status_code == 409 and len(_copies()) == 1


def test_another_customer_gets_404_and_nothing_is_sent(world, make_ticket, customer_api):
    """B's offer and B's invoice cannot be used by A."""
    _tid, aid, number = _offer(world, make_ticket, who="b")
    for path in ("confirm", "decline"):
        assert customer_api.post(f"/api/portal/invoice-actions/{aid}/{path}").status_code == 404
    assert customer_api.post(f"/api/portal/invoices/{number}/send").status_code == 404 and _copies() == []


def test_two_clicks_at_once_send_one_copy(world, make_ticket):
    """Two simultaneous confirms send once: one 200, one 409."""
    _tid, aid, _n = _offer(world, make_ticket)
    codes = []

    def click():
        """Confirms the offer and records the status code."""
        codes.append(signed_in_client(db.query("SELECT * FROM users WHERE id=?", (world["a"],))[0]).post(f"/api/portal/invoice-actions/{aid}/confirm").status_code)
    threads = [threading.Thread(target=click) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(codes) == [200, 409] and len(_copies()) == 1


def test_an_old_declined_or_unsendable_offer_sends_nothing(world, make_ticket, customer_api):
    """Offers older than 7 days expire, a declined one is final, and an invoice that no longer exists or an account that lost its email cannot be sent."""
    _t, old, _n = _offer(world, make_ticket)
    db.execute("UPDATE pending_actions SET proposed_at=DATEADD(DAY,-8,SYSUTCDATETIME()) WHERE id=?", (old,))
    assert customer_api.post(f"/api/portal/invoice-actions/{old}/confirm").status_code == 409
    _t, dec, _n = _offer(world, make_ticket)
    assert customer_api.post(f"/api/portal/invoice-actions/{dec}/decline").status_code == 200
    assert customer_api.post(f"/api/portal/invoice-actions/{dec}/confirm").status_code == 409
    _t, gone, number = _offer(world, make_ticket)
    db.execute("DELETE FROM invoices WHERE invoice_number=?", (number,))
    assert customer_api.post(f"/api/portal/invoice-actions/{gone}/confirm").status_code == 409
    n2 = world["invoice"]()
    _t, noemail, _n = _offer(world, make_ticket, number=n2)
    db.execute("UPDATE users SET email=NULL WHERE id=?", (world["a"],))
    assert customer_api.post(f"/api/portal/invoice-actions/{noemail}/confirm").status_code == 409
    assert _copies() == []


def test_limits_three_per_invoice_and_ten_per_customer_a_day(world, customer_api):
    """The fourth copy of one invoice is a 429; across invoices the eleventh copy of the day is a 429."""
    first = world["invoice"]()
    assert [customer_api.post(f"/api/portal/invoices/{first}/send").status_code for _ in range(4)] == [201, 201, 201, 429]
    others = [world["invoice"]() for _ in range(4)]
    codes = [customer_api.post(f"/api/portal/invoices/{n}/send").status_code for n in others for _ in range(2)]
    assert codes[:7] == [201] * 7 and codes[7] == 429 and len(_copies()) == 10


def test_a_failed_send_frees_the_action_and_says_so(world, make_ticket, customer_api, monkeypatch):
    """When the email transport fails the answer is a 502, nothing counts against the limit and the audit says not sent."""
    from app import outbox
    _t, aid, _n = _offer(world, make_ticket)
    monkeypatch.setitem(outbox.TRANSPORTS, "mock", lambda *a: (_ for _ in ()).throw(RuntimeError("down")))
    assert customer_api.post(f"/api/portal/invoice-actions/{aid}/confirm").status_code == 502
    assert db.query("SELECT status FROM pending_actions WHERE id=?", (aid,))[0]["status"] == "expired"
    assert db.query("SELECT COUNT(*) AS n FROM audit_log WHERE action='invoice_send_failed'")[0]["n"] == 1


# ------------------------------------------------------------------ views
def test_the_account_page_shows_the_masked_email_only_when_there_is_one(world, customer_api):
    """The account response carries the masked email (never the full one); with no email it is null, which hides the buttons."""
    world["invoice"]()
    r = customer_api.get("/api/portal/account")
    assert r.json()["email_hint"] == "z***@example.com" and EMAIL not in r.text
    db.execute("UPDATE users SET email=NULL WHERE id=?", (world["a"],))
    assert customer_api.get("/api/portal/account").json()["email_hint"] is None


def test_the_ticket_card_appears_only_after_the_reply_was_sent_and_ops_sees_it_read_only(world, make_ticket, customer_api, api):
    """A held reply shows no card; once sent it allows confirming; after confirming it says sent; ops sees the offer with the invoice number and cannot act."""
    tid, aid, number = _offer(world, make_ticket)
    db.execute("UPDATE tickets SET auto_reply_state='held' WHERE id=?", (tid,))
    assert customer_api.get(f"/api/portal/tickets/{tid}").json()["invoice_card"] is None
    db.execute("UPDATE tickets SET auto_reply_state='sent' WHERE id=?", (tid,))
    card = customer_api.get(f"/api/portal/tickets/{tid}").json()["invoice_card"]
    assert card["status"] == "proposed" and card["can_confirm"] and card["invoice_number"] == number and card["email_hint"] == "z***@example.com"
    rows = api.get(f"/api/tickets/{tid}").json()["customer_actions"]
    assert rows[0]["kind"] == "resend_invoice" and rows[0]["order"] == number
    assert api.post(f"/api/portal/invoice-actions/{aid}/confirm").status_code == 403
    customer_api.post(f"/api/portal/invoice-actions/{aid}/confirm")
    assert customer_api.get(f"/api/portal/tickets/{tid}").json()["invoice_card"]["status"] == "confirmed"


def test_sending_the_copy_solves_a_waiting_ticket_as_the_customer_but_declining_does_not(world, make_ticket, customer_api):
    """Confirming resolves the ticket by the customer with an audit line in words; declining leaves it waiting."""
    tid, aid, _n = _offer(world, make_ticket)
    t2, dec, _n2 = _offer(world, make_ticket)
    customer_api.post(f"/api/portal/invoice-actions/{dec}/decline")
    assert db.query("SELECT status FROM tickets WHERE id=?", (t2,))[0]["status"] == "waiting_customer"
    customer_api.post(f"/api/portal/invoice-actions/{aid}/confirm")
    assert db.query("SELECT status, resolved_by FROM tickets WHERE id=?", (tid,))[0] == {"status": "resolved", "resolved_by": "customer"}
    assert db.query("SELECT outcome FROM audit_log WHERE action='ticket_solved_by_action' AND ticket_id=?", (tid,))[0]["outcome"] == "Solved: the customer confirmed the change"
