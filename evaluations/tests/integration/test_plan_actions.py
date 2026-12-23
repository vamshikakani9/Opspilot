"""BR-27 step A3: pausing or cancelling AI Pro. Only the customer's own click changes the plan: offers on a ticket and the Account page."""
import threading

import pytest

from app import db, plan_actions
from helpers import signed_in_client

EMAIL = "zz_plan_a@example.com"


@pytest.fixture
def world(test_users):
    """Customer A (the test customer, with an email and an active monthly plan) and customer B with a plan of their own; all removed afterwards."""
    from app.auth import hash_password
    a = test_users["customer"]["id"]
    db.execute("DELETE FROM users WHERE username='zz_plan_b'")
    db.execute("UPDATE users SET email=? WHERE id=?", (EMAIL, a))
    b = db.execute("INSERT users (username, display_name, password_hash, role, email) VALUES ('zz_plan_b','Plan B',?,'customer','zz_plan_b@example.com')",
                   (hash_password("longenough1"),))
    sub_a = db.execute("INSERT subscriptions (customer_id, plan_code, status, renews_at) VALUES (?, 'ai_pro_monthly', 'active', '2027-02-01')", (a,))
    sub_b = db.execute("INSERT subscriptions (customer_id, plan_code, status, renews_at) VALUES (?, 'ai_pro_monthly', 'active', '2027-03-01')", (b,))
    yield {"a": a, "b": b, "sub_a": sub_a, "sub_b": sub_b}
    db.execute("DELETE FROM pending_actions WHERE customer_id IN (?,?)", (a, b))
    db.execute("DELETE FROM subscriptions WHERE customer_id IN (?,?)", (a, b))
    db.execute("DELETE FROM users WHERE id=?", (b,))
    db.execute("UPDATE users SET email=NULL WHERE id=?", (a,))
    db.execute("DELETE FROM outbox WHERE kind <> 'reply'")
    db.execute("DELETE FROM app_settings WHERE setting_key='action_plan_change_enabled'")


def _sub(sid):
    """Reads one subscription row."""
    return db.query("SELECT * FROM subscriptions WHERE id=?", (sid,))[0]


def _action(aid):
    """Reads one pending action row."""
    return db.query("SELECT * FROM pending_actions WHERE id=?", (aid,))[0]


def _offer(world, make_ticket, who="a", state="sent"):
    """Creates a ticket whose AI reply was sent and an offer on it for customer A (or B); returns (ticket id, action id)."""
    cid, sub = (world["a"], world["sub_a"]) if who == "a" else (world["b"], world["sub_b"])
    tid = make_ticket("Pause my plan", "Please pause my AI Pro plan", "zz_plan@example.com")
    db.execute("UPDATE tickets SET customer_user_id=?, auto_reply_state=?, status='waiting_customer' WHERE id=?", (cid, state, tid))
    aid = plan_actions.propose(tid, cid, {"id": sub}, "pause")
    return tid, aid


# ------------------------------------------------------------------ self-service from the Account page
def test_pausing_from_the_account_page_changes_only_the_customers_plan_and_is_audited_and_emailed(world, customer_api):
    """The plan is paused for 30 days, an action row records it with a 24-hour undo, the audit names the customer, a notice is sent, B is untouched."""
    invoices = db.query("SELECT COUNT(*) AS n FROM invoices")[0]["n"]
    r = customer_api.post("/api/portal/plan/change", json={"choice": "pause"})
    assert r.status_code == 201 and r.json()["plan"]["status"] == "paused" and r.json()["action"]["status"] == "confirmed"
    s = _sub(world["sub_a"])
    assert s["status"] == "paused" and s["paused_until"] is not None
    days = db.query("SELECT DATEDIFF(DAY, SYSUTCDATETIME(), CAST(? AS DATE)) AS d", (s["paused_until"],))[0]["d"]
    assert days in (29, 30)
    a = _action(r.json()["action"]["id"])
    assert a["ticket_id"] is None and a["status"] == "confirmed" and a["kind"] == "pause_plan"
    hours = db.query("SELECT DATEDIFF(MINUTE, decided_at, undo_until) AS m FROM pending_actions WHERE id=?", (a["id"],))[0]["m"]
    assert hours == 24 * 60
    row = db.query("SELECT actor, detail FROM audit_log WHERE action='plan_action_confirmed' ORDER BY id DESC")[0]
    assert row["actor"] == "zz_test_customer" and "self_service" in row["detail"]
    n = db.query("SELECT kind, to_email, body FROM outbox WHERE kind='plan_notice'")[0]
    assert n["to_email"] == EMAIL and "paused" in n["body"]
    assert _sub(world["sub_b"])["status"] == "active" and db.query("SELECT COUNT(*) AS n FROM invoices")[0]["n"] == invoices


def test_cancelling_ends_the_plan_at_its_renewal_date_and_keeps_that_date(world, customer_api):
    """Cancel means 'cancelling' with the renewal date unchanged; nothing is refunded or invoiced."""
    r = customer_api.post("/api/portal/plan/change", json={"choice": "cancel"})
    assert r.status_code == 201 and r.json()["plan"]["status"] == "cancelling" and r.json()["plan"]["renews_at"] == "2027-02-01"
    assert _sub(world["sub_a"])["status"] == "cancelling" and _action(r.json()["action"]["id"])["kind"] == "cancel_plan"
    assert "2027-02-01" in db.query("SELECT body FROM outbox WHERE kind='plan_notice'")[0]["body"]


@pytest.mark.parametrize("body,code", [({"choice": "refund"}, 422), ({"choice": ""}, 422), ({}, 422)])
def test_only_pause_or_cancel_are_accepted(body, code, world, customer_api):
    """Anything else is refused before the plan is touched."""
    assert customer_api.post("/api/portal/plan/change", json=body).status_code == code
    assert _sub(world["sub_a"])["status"] == "active"


def test_no_plan_or_an_already_changed_plan_is_a_409_and_nothing_changes(world, customer_api):
    """A second click, a paused plan and a customer without a plan all get 409."""
    assert customer_api.post("/api/portal/plan/change", json={"choice": "pause"}).status_code == 201
    again = customer_api.post("/api/portal/plan/change", json={"choice": "cancel"})
    assert again.status_code == 409 and "already paused" in again.json()["detail"]
    db.execute("DELETE FROM pending_actions WHERE customer_id=?", (world["a"],))
    db.execute("DELETE FROM subscriptions WHERE customer_id=?", (world["a"],))
    assert customer_api.post("/api/portal/plan/change", json={"choice": "pause"}).status_code == 409


def test_two_clicks_at_the_same_moment_change_the_plan_once(world):
    """The guarded UPDATE lets one of two simultaneous requests win."""
    codes, clients = [], [signed_in_client({"id": world["a"]}), signed_in_client({"id": world["a"]})]

    def go(c):
        """Posts one pause request."""
        codes.append(c.post("/api/portal/plan/change", json={"choice": "pause"}).status_code)
    threads = [threading.Thread(target=go, args=(c,)) for c in clients]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(codes) == [201, 409]
    assert db.query("SELECT COUNT(*) AS n FROM pending_actions WHERE customer_id=?", (world["a"],))[0]["n"] == 1


def test_a_customer_may_change_the_plan_ten_times_a_day_at_most(world, customer_api):
    """The eleventh change of the day is a 429."""
    for _ in range(10):
        db.execute("INSERT pending_actions (ticket_id, customer_id, kind, status) VALUES (NULL, ?, 'pause_plan', 'undone')", (world["a"],))
    assert customer_api.post("/api/portal/plan/change", json={"choice": "pause"}).status_code == 429
    assert _sub(world["sub_a"])["status"] == "active"


def test_the_ai_switch_does_not_affect_self_service(world, customer_api, lead_api):
    """With the plan change switch off the Account page still works."""
    lead_api.put("/api/settings/actions/plan_change", json={"enabled": False})
    assert customer_api.post("/api/portal/plan/change", json={"choice": "pause"}).status_code == 201


def test_the_account_page_reports_can_change_and_the_undoable_change(world, customer_api):
    """can_change is true for an active plan; after a change it is false and the undoable action is listed with its deadline."""
    d = customer_api.get("/api/portal/account").json()
    assert d["can_change"] is True and d["plan_action"] is None
    aid = customer_api.post("/api/portal/plan/change", json={"choice": "pause"}).json()["action"]["id"]
    d = customer_api.get("/api/portal/account").json()
    assert d["can_change"] is False and d["plan_action"]["id"] == aid and d["plan_action"]["choice"] == "pause" and d["plan_action"]["undo_until"].endswith("Z")
    assert set(d["plan_action"]) == {"id", "choice", "status", "undo_until"}


# ------------------------------------------------------------------ undo
def test_undo_puts_the_plan_back_within_24_hours_and_is_audited(world, customer_api):
    """Active again, paused_until cleared, action undone, audit row, notice; a second undo is a 409."""
    aid = customer_api.post("/api/portal/plan/change", json={"choice": "pause"}).json()["action"]["id"]
    r = customer_api.post(f"/api/portal/actions/{aid}/undo")
    assert r.status_code == 200 and r.json()["plan"]["status"] == "active" and r.json()["action"]["status"] == "undone"
    s = _sub(world["sub_a"])
    assert s["status"] == "active" and s["paused_until"] is None
    assert db.query("SELECT actor FROM audit_log WHERE action='plan_action_undone'")[0]["actor"] == "zz_test_customer"
    assert customer_api.post(f"/api/portal/actions/{aid}/undo").status_code == 409
    assert db.query("SELECT COUNT(*) AS n FROM outbox WHERE kind='plan_notice'")[0]["n"] == 2


def test_undo_after_the_window_or_for_someone_elses_action_is_refused(world, customer_api):
    """After 24 hours: 409 and the plan stays changed. Another customer's action id: 404."""
    aid = customer_api.post("/api/portal/plan/change", json={"choice": "cancel"}).json()["action"]["id"]
    db.execute("UPDATE pending_actions SET undo_until = DATEADD(MINUTE, -1, SYSUTCDATETIME()) WHERE id=?", (aid,))
    assert customer_api.post(f"/api/portal/actions/{aid}/undo").status_code == 409
    assert _sub(world["sub_a"])["status"] == "cancelling"
    other = signed_in_client({"id": world["b"]})
    assert other.post(f"/api/portal/actions/{aid}/undo").status_code == 404


# ------------------------------------------------------------------ an offer on a ticket
def test_confirming_an_offer_performs_the_chosen_change_and_audits_it_with_the_ticket(world, customer_api, make_ticket):
    """The customer may choose either button whatever was highlighted; the plan changes once, the action row records the choice and the audit names the ticket."""
    tid, aid = _offer(world, make_ticket)
    r = customer_api.post(f"/api/portal/actions/{aid}/confirm", json={"choice": "cancel"})
    assert r.status_code == 200 and r.json()["plan"]["status"] == "cancelling" and r.json()["action"]["choice"] == "cancel"
    a = _action(aid)
    assert a["status"] == "confirmed" and a["kind"] == "cancel_plan" and a["undo_until"] is not None
    row = db.query("SELECT actor, ticket_id FROM audit_log WHERE action='plan_action_confirmed' ORDER BY id DESC")[0]
    assert row["actor"] == "zz_test_customer" and row["ticket_id"] == tid
    assert db.query("SELECT status, resolved_by FROM tickets WHERE id=?", (tid,))[0] == {"status": "resolved", "resolved_by": "customer"}   # the customer confirmed the change


def test_an_offer_works_once_and_declining_leaves_the_plan_alone(world, customer_api, make_ticket):
    """Confirm twice: 409. Decline: plan untouched, then a confirm is 409."""
    _, aid = _offer(world, make_ticket)
    assert customer_api.post(f"/api/portal/actions/{aid}/confirm", json={"choice": "pause"}).status_code == 200
    assert customer_api.post(f"/api/portal/actions/{aid}/confirm", json={"choice": "pause"}).status_code == 409
    _, aid2 = _offer(world, make_ticket)
    db.execute("UPDATE subscriptions SET status='active', paused_until=NULL WHERE id=?", (world["sub_a"],))
    assert customer_api.post(f"/api/portal/actions/{aid2}/decline").json()["action"]["status"] == "declined"
    assert _sub(world["sub_a"])["status"] == "active"
    assert customer_api.post(f"/api/portal/actions/{aid2}/confirm", json={"choice": "pause"}).status_code == 409
    assert db.query("SELECT actor FROM audit_log WHERE action='plan_action_declined'")[0]["actor"] == "zz_test_customer"


def test_another_customers_offer_is_a_404_and_changes_nothing(world, customer_api, make_ticket):
    """A cannot confirm, decline or undo B's offer, and B's plan stays active."""
    _, aid = _offer(world, make_ticket, "b")
    for call in (lambda: customer_api.post(f"/api/portal/actions/{aid}/confirm", json={"choice": "cancel"}),
                 lambda: customer_api.post(f"/api/portal/actions/{aid}/decline"), lambda: customer_api.post(f"/api/portal/actions/{aid}/undo")):
        assert call().status_code == 404
    assert _sub(world["sub_b"])["status"] == "active" and _sub(world["sub_a"])["status"] == "active" and _action(aid)["status"] == "proposed"


def test_an_offer_expires_after_seven_days(world, customer_api, make_ticket):
    """An old offer is marked expired and refused; the plan is not touched."""
    _, aid = _offer(world, make_ticket)
    db.execute("UPDATE pending_actions SET proposed_at = DATEADD(DAY, -8, SYSUTCDATETIME()) WHERE id=?", (aid,))
    r = customer_api.post(f"/api/portal/actions/{aid}/confirm", json={"choice": "pause"})
    assert r.status_code == 409 and "expired" in r.json()["detail"]
    assert _action(aid)["status"] == "expired" and _sub(world["sub_a"])["status"] == "active"


def test_when_the_plan_changed_after_the_offer_nothing_is_done(world, customer_api, make_ticket):
    """The plan was paused some other way: confirming gets 409, the action is expired and the plan keeps its state."""
    _, aid = _offer(world, make_ticket)
    db.execute("UPDATE subscriptions SET status='cancelled' WHERE id=?", (world["sub_a"],))
    r = customer_api.post(f"/api/portal/actions/{aid}/confirm", json={"choice": "pause"})
    assert r.status_code == 409 and _action(aid)["status"] == "expired" and _sub(world["sub_a"])["status"] == "cancelled"
    assert db.query("SELECT COUNT(*) AS n FROM audit_log WHERE action='plan_action_failed'")[0]["n"] == 1


def test_the_offer_switch_does_not_block_an_offer_already_made(world, customer_api, lead_api, make_ticket):
    """The switch stops new AI offers only; the customer can still use one they already have."""
    _, aid = _offer(world, make_ticket)
    lead_api.put("/api/settings/actions/plan_change", json={"enabled": False})
    assert customer_api.post(f"/api/portal/actions/{aid}/confirm", json={"choice": "pause"}).status_code == 200


# ------------------------------------------------------------------ what the pages see
def test_the_ticket_card_appears_only_after_the_reply_was_sent_and_has_a_fixed_shape(world, customer_api, make_ticket):
    """Held or not yet decided: no card. Sent: the card with its keys; after confirming it carries the undo deadline."""
    tid, aid = _offer(world, make_ticket, state="held")
    assert customer_api.get(f"/api/portal/tickets/{tid}").json()["plan_card"] is None
    db.execute("UPDATE tickets SET auto_reply_state='sent' WHERE id=?", (tid,))
    card = customer_api.get(f"/api/portal/tickets/{tid}").json()["plan_card"]
    assert set(card) == {"id", "choice", "status", "undo_until", "highlight", "can_confirm", "plan"} and card["can_confirm"] is True
    assert card["highlight"] == "pause" and card["status"] == "proposed" and card["plan"]["plan_label"] == "Lumo AI Pro, monthly"
    customer_api.post(f"/api/portal/actions/{aid}/confirm", json={"choice": "pause"})
    card = customer_api.get(f"/api/portal/tickets/{tid}").json()["plan_card"]
    assert card["status"] == "confirmed" and card["undo_until"].endswith("Z") and card["can_confirm"] is False
    assert not {"confidence", "checks", "reason", "auto_reply_state"} & set(card)


def test_ops_see_the_offer_and_what_the_customer_did_but_cannot_act(world, make_ticket, api, lead_api):
    """The ops ticket page lists the action rows read-only; there is no ops route that confirms one."""
    tid, aid = _offer(world, make_ticket)
    actions = api.get(f"/api/tickets/{tid}").json()["customer_actions"]
    assert [a["id"] for a in actions] == [aid] and actions[0]["status"] == "proposed" and set(actions[0]) == {"id", "kind", "status", "highlight", "order", "proposed_at", "decided_at", "undo_until"}
    for client in (api, lead_api):
        assert client.post(f"/api/portal/actions/{aid}/confirm", json={"choice": "pause"}).status_code == 403
    assert _sub(world["sub_a"])["status"] == "active"


def test_the_highlight_only_marks_a_button():
    """Words decide which button is highlighted; both or neither mentioned highlights none."""
    assert plan_actions.highlight("Can I pause my plan for a month?") == "pause"
    assert plan_actions.highlight("Please cancel my AI Pro") == "cancel"
    assert plan_actions.highlight("I want to cancel or pause it") is None
    assert plan_actions.highlight("What does AI Pro include?") is None
