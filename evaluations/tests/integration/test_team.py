"""Ops screens and ownership (BR-23): who may decide a draft, reassigning with a reason, capacity and the lead's override,
the team load and the assignee fields. Real test database, temporary ops users, scripted fake Claude."""
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import db
from helpers import FakeClient, message, signed_in_client, tool_use
from llm import client as llm_client

CUSTOMER = "zz_team_customer@example.com"


def _make_user(key, role, cats, max_open, active):
    """Inserts a temporary ops user with a profile and main expertise; returns its id."""
    uid = db.execute("INSERT users (username, display_name, password_hash, role, is_active) VALUES (?,?,?,?,?)",
                     (f"zz_team_{key}", f"Team {key.upper()}", "x", role, 1 if active else 0))
    db.execute("INSERT ops_profiles (user_id, max_open, active) VALUES (?,?,1)", (uid, max_open))
    for cat in cats:
        db.execute("INSERT ops_expertise (user_id, category, level) VALUES (?,?,'main')", (uid, cat))
    return uid


@pytest.fixture
def staff(side_effect_cleanup):
    """A lead (billing), two billing specialists a and b, a technical specialist c and an inactive billing specialist d; each
    entry has id, username and a signed-in client. Their tickets are released and the users deleted afterwards."""
    spec = {"lead": ("ops_lead", ("billing",), 5, True), "a": ("ops_specialist", ("billing",), 8, True),
            "b": ("ops_specialist", ("billing",), 8, True), "c": ("ops_specialist", ("technical",), 8, True),
            "d": ("ops_specialist", ("billing",), 8, False)}
    out = {}
    for key, (role, cats, max_open, active) in spec.items():
        uid = _make_user(key, role, cats, max_open, active)
        out[key] = {"id": uid, "username": f"zz_team_{key}", "client": signed_in_client({"id": uid})}
    yield out
    for p in out.values():
        db.execute("UPDATE tickets SET assigned_to=NULL WHERE assigned_to=?", (p["id"],))
        db.execute("DELETE FROM sessions WHERE user_id=?", (p["id"],))
        db.execute("DELETE FROM users WHERE id=?", (p["id"],))


@pytest.fixture
def ticket(make_ticket):
    """Makes a temporary analysed ticket (billing, triaged), optionally owned by a staff member."""
    def make(owner=None, category="billing", status="triaged", **cols):
        """Creates the ticket, then applies the owner and any extra column values."""
        tid = make_ticket("EVAL team", "body", CUSTOMER)
        db.execute("UPDATE tickets SET category=?, status=? WHERE id=?", (category, status, tid))
        if owner:
            db.execute("UPDATE tickets SET assigned_to=?, assignment_source='claude', assignment_reason='first pick' WHERE id=?", (owner["id"], tid))
        for k, v in cols.items():
            db.execute(f"UPDATE tickets SET {k}=? WHERE id=?", (v, tid))
        return tid
    yield make
    db.execute("UPDATE tickets SET similar_ticket_id=NULL WHERE customer_email=?", (CUSTOMER,))   # lets make_ticket delete them


def _row(tid):
    """Reads one ticket row."""
    return db.query("SELECT * FROM tickets WHERE id=?", (tid,))[0]


def _audit(tid, action):
    """Reads a ticket's audit rows of one kind."""
    return db.query("SELECT actor, detail, outcome FROM audit_log WHERE ticket_id=? AND action=? ORDER BY id", (tid, action))


def _pending(tid):
    """Inserts a pending draft for the ticket and returns its id."""
    return db.execute("INSERT replies (ticket_id, draft) VALUES (?,?)", (tid, "Draft reply"))


def _move(who, tid, to, reason="Better fit for this one", **extra):
    """Calls the reassign route as one staff member."""
    return who["client"].post(f"/api/tickets/{tid}/reassign", json={"assignee_id": to["id"], "reason": reason, **extra})


# ------------------------------------------------------------------ deciding a draft

@pytest.mark.parametrize("who,owner,allowed", [("a", "a", True), ("lead", "a", True), ("b", "a", False), ("b", None, False), ("lead", None, True)],
                         ids=["assignee", "lead", "another specialist", "specialist on unassigned", "lead on unassigned"])
@pytest.mark.parametrize("action", ["approve", "reject"])
def test_only_the_assignee_or_the_lead_can_decide_a_draft(action, who, owner, allowed, staff, ticket):
    """Others get 403, the reply stays pending, nothing is sent and the refusal is audited under the person who tried."""
    tid = ticket(staff[owner] if owner else None)
    rid = _pending(tid)
    r = staff[who]["client"].post(f"/api/replies/{rid}/{action}", json={})
    status = db.query("SELECT status FROM replies WHERE id=?", (rid,))[0]["status"]
    sent = db.query("SELECT COUNT(*) AS n FROM outbox WHERE ticket_id=?", (tid,))[0]["n"]
    if allowed:
        assert r.status_code == 200 and status == ("sent" if action == "approve" else "rejected")
    else:
        assert r.status_code == 403 and status == "pending" and sent == 0
        assert [x["actor"] for x in _audit(tid, "action_denied")] == [staff[who]["username"]]
        assert "assignee or the ops lead" in r.json()["detail"]


def test_regenerate_is_refused_before_any_paid_call(staff, ticket, monkeypatch):
    """A specialist who does not own the ticket cannot spend a Claude call on it, and the draft stays as it was."""
    fake = FakeClient(message(tool_use("draft_reply", {"draft": "New"})))
    monkeypatch.setattr(llm_client, "client", fake)
    tid = ticket(staff["a"])
    rid = _pending(tid)
    assert staff["b"]["client"].post(f"/api/replies/{rid}/regenerate", json={}).status_code == 403
    assert fake.calls == [] and db.query("SELECT status FROM replies WHERE id=?", (rid,))[0]["status"] == "pending"


def test_other_work_on_someone_elses_ticket_stays_open_to_every_ops_user(staff, ticket, monkeypatch):
    """Editing and drafting are not decisions: any ops user may do them; the draft stays pending for the assignee."""
    monkeypatch.setattr(llm_client, "client", FakeClient(message(tool_use("draft_reply", {"draft": "Hello"}))))
    tid = ticket(staff["a"])
    assert staff["b"]["client"].patch(f"/api/tickets/{tid}", json={"subject": "Edited by b"}).status_code == 200
    assert staff["b"]["client"].post(f"/api/tickets/{tid}/draft").status_code == 200
    assert db.query("SELECT status FROM replies WHERE ticket_id=?", (tid,))[0]["status"] == "pending"


# ------------------------------------------------------------------ reassigning

def test_the_lead_can_reassign_and_everything_is_recorded(staff, ticket):
    """The new owner, source manual, the reason and time are saved, the similar ticket is kept and the audit row names the old owner."""
    other = ticket()
    tid = ticket(staff["a"], similar_ticket_id=other)
    before = _row(tid)["assigned_at"]
    r = _move(staff["lead"], tid, staff["b"], "Anita is out this week")
    assert r.status_code == 200
    row = _row(tid)
    assert (row["assigned_to"], row["assignment_source"], row["assignment_reason"]) == (staff["b"]["id"], "manual", "Anita is out this week")
    assert row["similar_ticket_id"] == other and row["assigned_at"] != before
    (audit,) = _audit(tid, "ticket_assigned")
    assert audit["actor"] == "zz_team_lead" and "source=manual" in audit["detail"] and "Anita is out this week" in audit["detail"]
    assert f"previous={staff['a']['id']}" in audit["detail"]


def test_the_current_assignee_can_hand_their_ticket_over(staff, ticket):
    """A specialist may reassign their own ticket to a colleague who covers it."""
    tid = ticket(staff["a"])
    assert _move(staff["a"], tid, staff["b"]).status_code == 200 and _row(tid)["assigned_to"] == staff["b"]["id"]


def test_a_specialist_cannot_take_someone_elses_ticket_or_an_unassigned_one(staff, ticket):
    """Taking a ticket for yourself is refused with 403 and audited; nothing moves."""
    mine, free = ticket(staff["a"]), ticket()
    for tid in (mine, free):
        before = _row(tid)["assigned_to"]
        assert _move(staff["b"], tid, staff["b"]).status_code == 403
        assert _row(tid)["assigned_to"] == before
        assert [x["actor"] for x in _audit(tid, "action_denied")] == ["zz_team_b"]


def test_the_lead_assigns_an_unassigned_ticket(staff, ticket):
    """A Needs a lead ticket gets its first owner from the lead."""
    tid = ticket(assignment_source="needs_lead", assignment_reason="No specialist has capacity")
    assert _move(staff["lead"], tid, staff["a"]).status_code == 200
    row = _row(tid)
    assert (row["assigned_to"], row["assignment_source"]) == (staff["a"]["id"], "manual")
    assert "previous=none" in _audit(tid, "ticket_assigned")[0]["detail"]


@pytest.mark.parametrize("reason", ["", "   ", "ab", "x" * 301], ids=["empty", "blank", "too short", "too long"])
def test_a_reason_of_3_to_300_characters_is_required(reason, staff, ticket):
    """Without a usable reason nothing is saved."""
    tid = ticket(staff["a"])
    assert _move(staff["lead"], tid, staff["b"], reason).status_code == 422
    assert _row(tid)["assigned_to"] == staff["a"]["id"]
    assert staff["lead"]["client"].post(f"/api/tickets/{tid}/reassign", json={"assignee_id": staff["b"]["id"]}).status_code == 422


def test_a_full_person_is_refused_until_the_lead_overrides(staff, ticket):
    """A full specialist cannot be chosen by default; the lead can go over capacity, which is audited as such. A specialist cannot."""
    db.execute("UPDATE ops_profiles SET max_open=1 WHERE user_id=?", (staff["b"]["id"],))
    ticket(staff["b"])
    tid = ticket(staff["a"])
    r = _move(staff["lead"], tid, staff["b"])
    assert r.status_code == 409 and r.json()["code"] == "capacity" and _row(tid)["assigned_to"] == staff["a"]["id"]
    assert _move(staff["a"], tid, staff["b"], allow_over_capacity=True).status_code == 403
    assert _move(staff["lead"], tid, staff["b"], allow_over_capacity=True).status_code == 200
    assert _row(tid)["assigned_to"] == staff["b"]["id"] and "over capacity 2/1" in _audit(tid, "ticket_assigned")[0]["outcome"]


@pytest.mark.parametrize("target,status,code", [
    ("c", 422, "expertise"), ("d", 422, "inactive"), ("a", 422, ""), ("customer", 422, "target"), ("nobody", 422, "target")],
    ids=["does not cover the category", "inactive", "already assigned", "a customer", "unknown id"])
def test_unsuitable_targets_are_refused_and_nothing_changes(target, status, code, staff, ticket, test_users):
    """Wrong expertise, inactive, a customer, an unknown id and the current owner are all refused."""
    tid = ticket(staff["a"])
    to = {"customer": {"id": test_users["customer"]["id"]}, "nobody": {"id": 999999999}}.get(target) or staff[target]
    r = _move(staff["lead"], tid, to)
    assert r.status_code == status and (not code or r.json()["code"] == code) and _row(tid)["assigned_to"] == staff["a"]["id"]


def test_a_resolved_ticket_or_one_without_a_category_or_a_missing_one_is_refused(staff, ticket):
    """Resolved and category-less tickets give 409 (the lead can analyse or set a category first); an unknown id gives 404."""
    done = ticket(staff["a"], status="resolved")
    nocat = ticket(staff["a"], category=None)
    assert _move(staff["lead"], done, staff["b"]).status_code == 409
    r = _move(staff["lead"], nocat, staff["b"])
    assert r.status_code == 409 and r.json()["code"] == "category"
    assert _move(staff["lead"], 999999999, staff["b"]).status_code == 404


def test_a_pending_draft_stays_pending_and_the_new_owner_decides_it(staff, ticket):
    """Reassigning does not touch the draft; the old owner can no longer approve it, the new one can."""
    tid = ticket(staff["a"])
    rid = _pending(tid)
    assert _move(staff["a"], tid, staff["b"]).status_code == 200
    assert db.query("SELECT status FROM replies WHERE id=?", (rid,))[0]["status"] == "pending"
    assert staff["a"]["client"].post(f"/api/replies/{rid}/approve", json={}).status_code == 403
    assert staff["b"]["client"].post(f"/api/replies/{rid}/approve", json={}).status_code == 200


def test_two_reassignments_cannot_take_the_last_slot(staff, ticket):
    """With one slot left, two simultaneous reassignments to the same person: exactly one succeeds."""
    db.execute("UPDATE ops_profiles SET max_open=1 WHERE user_id=?", (staff["b"]["id"],))
    tids = [ticket(staff["a"]), ticket(staff["a"])]
    barrier = threading.Barrier(2)

    def go(tid):
        """Waits for the other thread, then reassigns one ticket as the lead and returns the status code."""
        client = signed_in_client({"id": staff["lead"]["id"]})
        barrier.wait()
        return client.post(f"/api/tickets/{tid}/reassign", json={"assignee_id": staff["b"]["id"], "reason": "balancing load"}).status_code
    with ThreadPoolExecutor(2) as pool:
        codes = sorted(pool.map(go, tids))
    assert codes == [200, 409]
    assert db.query("SELECT COUNT(*) AS n FROM tickets WHERE assigned_to=? AND status<>'resolved'", (staff["b"]["id"],))[0]["n"] == 1


# ------------------------------------------------------------------ team, list and detail

def test_the_team_route_lists_active_ops_users_with_their_load(staff, ticket, api):
    """Each entry has the load and expertise; customers and inactive people are left out."""
    ticket(staff["a"]), ticket(staff["a"], status="resolved")
    people = {p["username"]: p for p in api.get("/api/team").json()}
    a = people["zz_team_a"]
    assert (a["display_name"], a["role"], a["open_count"], a["max_open"], a["free"], a["main"], a["also"]) == ("Team A", "ops_specialist", 1, 8, 7, ["billing"], [])
    assert "zz_team_d" not in people and "zz_test_customer" not in people and people["zz_team_lead"]["role"] == "ops_lead"


def test_the_list_and_detail_carry_the_assignee_and_what_this_user_may_do(staff, ticket):
    """Assignee name and username are in both; the detail says whether the signed-in user may decide a draft or reassign."""
    mine, free = ticket(staff["a"]), ticket()
    listed = {t["id"]: t for t in staff["b"]["client"].get("/api/tickets").json()}
    assert (listed[mine]["assignee_name"], listed[mine]["assignee_username"]) == ("Team A", "zz_team_a")
    assert listed[free]["assignee_name"] is None
    flags = {who: (lambda d: (d["can_decide"], d["can_reassign"]))(staff[who]["client"].get(f"/api/tickets/{mine}").json()) for who in ("a", "b", "lead")}
    assert flags == {"a": (True, True), "b": (False, False), "lead": (True, True)}
    assert staff["b"]["client"].get(f"/api/tickets/{free}").json()["can_decide"] is False
    assert staff["lead"]["client"].get(f"/api/tickets/{free}").json()["can_decide"] is True


def test_starting_batch_analysis_is_for_the_lead_only(staff):
    """A specialist gets 403 starting it but can still read its progress."""
    assert staff["a"]["client"].post("/api/triage/backlog").status_code == 403
    assert staff["a"]["client"].get("/api/triage/backlog").status_code == 200


def test_customers_cannot_use_the_team_routes(customer_api):
    """The team list and reassign are ops-only."""
    assert customer_api.get("/api/team").status_code == 403
    assert customer_api.post("/api/tickets/1/reassign", json={"assignee_id": 1, "reason": "abc"}).status_code == 403


def test_every_seeded_assignment_is_to_someone_who_covers_the_category():
    """The demo history never gives a ticket to a person without that category as main or also-handles expertise."""
    bad = db.query("SELECT t.id, t.category, u.username FROM tickets t JOIN users u ON u.id = t.assigned_to "
                   "WHERE t.assigned_to IS NOT NULL AND t.category IS NOT NULL AND NOT EXISTS "
                   "(SELECT 1 FROM ops_expertise e WHERE e.user_id = t.assigned_to AND e.category = t.category)")
    assert bad == []
