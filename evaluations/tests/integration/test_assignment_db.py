"""Database checks of the assignment engine: roster, the atomic assign, Needs a lead, continuity, constraints and the seed."""
import threading

import pyodbc
import pytest

import migrate
from app import assignment as a
from app import db

CUSTOMER = "zz_assign_customer@example.com"


def _make_user(name, role="ops_specialist", max_open=1, cats=("billing",), profile_active=True, is_active=True):
    """Inserts a temporary ops user with a profile and main expertise; returns its id."""
    uid = db.execute("INSERT users (username, display_name, password_hash, role, is_active) VALUES (?,?,?,?,?)",
                     (name, name, "x", role, 1 if is_active else 0))
    if role != "customer":
        db.execute("INSERT ops_profiles (user_id, max_open, active) VALUES (?,?,?)", (uid, max_open, 1 if profile_active else 0))
        for cat in cats:
            db.execute("INSERT ops_expertise (user_id, category, level) VALUES (?,?,'main')", (uid, cat))
    return uid


@pytest.fixture
def ops(side_effect_cleanup):
    """Factory for temporary ops users; their tickets are released and the users deleted afterwards."""
    ids = []

    def make(name, **kw):
        """Creates one temporary ops user and returns its id."""
        ids.append(_make_user(f"zz_assign_{name}", **kw))
        return ids[-1]

    yield make
    for uid in ids:
        db.execute("UPDATE tickets SET assigned_to=NULL WHERE assigned_to=?", (uid,))
        db.execute("DELETE FROM users WHERE id=?", (uid,))


@pytest.fixture
def tickets(make_ticket):
    """Makes temporary tickets that already have a category (as after analysis)."""
    def make(category="billing", status="new", email=CUSTOMER):
        """Creates one temporary ticket with the given category and status and returns its id."""
        tid = make_ticket("EVAL assignment", "body", email)
        db.execute("UPDATE tickets SET category=?, status=? WHERE id=?", (category, status, tid))
        return tid
    return make


def _row(tid):
    """Reads one ticket row."""
    return db.query("SELECT * FROM tickets WHERE id=?", (tid,))[0]


def _open(uid):
    """Counts a user's open tickets the way the engine does."""
    return db.query("SELECT COUNT(*) AS n FROM tickets WHERE assigned_to=? AND status<>'resolved'", (uid,))[0]["n"]


# ------------------------------------------------------------------ the roster

def test_the_roster_counts_open_tickets_including_drafts_but_not_resolved(ops, tickets):
    """New, triaged and drafted tickets count as open; resolved ones do not."""
    uid = ops("roster", max_open=5)
    for status in ("new", "triaged", "drafted", "resolved"):
        db.execute("UPDATE tickets SET assigned_to=? WHERE id=?", (uid, tickets(status=status)))
    me = next(p for p in a.load_roster() if p.username == "zz_assign_roster")
    assert (me.open_count, me.max_open, me.free, me.main) == (3, 5, 2, frozenset({"billing"}))


def test_the_roster_leaves_out_customers_and_marks_leave_and_inactive_accounts(ops):
    """Customers are never in the roster; both kinds of off switch make a person inactive."""
    ops("leave", profile_active=False)
    ops("closed", is_active=False)
    cust = _make_user("zz_assign_cust", role="customer")
    try:
        roster = {p.username: p for p in a.load_roster()}
        assert "zz_assign_cust" not in roster
        assert not roster["zz_assign_leave"].active and not roster["zz_assign_closed"].active
    finally:
        db.execute("DELETE FROM users WHERE id=?", (cust,))


# ------------------------------------------------------------------ assign

def test_assign_saves_the_assignment_and_audits_it(ops, tickets):
    """The ticket gets the assignee, reason, source and time, and an audit row names the actor."""
    uid, tid = ops("a"), tickets()
    r = a.assign(tid, uid, "claude", "Billing is their main area", "tester", similar_ticket_id=None)
    row = _row(tid)
    assert r.ok and row["assigned_to"] == uid and row["assignment_source"] == "claude" and row["assigned_at"] is not None
    assert row["assignment_reason"] == "Billing is their main area"
    log = db.query("SELECT actor, detail FROM audit_log WHERE ticket_id=? AND action='ticket_assigned'", (tid,))
    assert len(log) == 1 and log[0]["actor"] == "tester" and "assignee=zz_assign_a" in log[0]["detail"]


@pytest.mark.parametrize("kwargs,message", [
    ({"cats": ("shipping",)}, "does not cover billing"),
    ({"profile_active": False}, "is not active"),
    ({"is_active": False}, "is not active"),
])
def test_assign_refuses_who_fails_a_hard_rule_and_changes_nothing(ops, tickets, kwargs, message):
    """Not covering the category, being on leave or a closed account are all refused with no change."""
    uid, tid = ops("b", **kwargs), tickets()
    r = a.assign(tid, uid, "claude", "r", "tester")
    assert not r.ok and message in r.reason and _row(tid)["assigned_to"] is None
    assert not db.query("SELECT 1 AS x FROM audit_log WHERE ticket_id=? AND action='ticket_assigned'", (tid,))


def test_assign_refuses_a_customer_an_unknown_user_a_missing_ticket_and_a_bad_source(ops, tickets):
    """Only ops users can be assigned, on a real ticket, with a known source."""
    tid = tickets()
    cust = _make_user("zz_assign_c2", role="customer")
    try:
        assert not a.assign(tid, cust, "claude", "r", "t").ok
        assert not a.assign(tid, 99999999, "claude", "r", "t").ok
        uid = ops("c")
        assert "not found" in a.assign(99999999, uid, "claude", "r", "t").reason
        assert not a.assign(tid, uid, "needs_lead", "r", "t").ok and not a.assign(tid, uid, "bogus", "r", "t").ok
    finally:
        db.execute("DELETE FROM users WHERE id=?", (cust,))


def test_assign_refuses_a_resolved_ticket_and_one_without_a_category(ops, tickets):
    """A finished ticket is not assigned, and the expertise rule needs the category."""
    uid = ops("d")
    assert "resolved" in a.assign(tickets(status="resolved"), uid, "claude", "r", "t").reason
    nocat = tickets()
    db.execute("UPDATE tickets SET category=NULL WHERE id=?", (nocat,))
    assert "no category" in a.assign(nocat, uid, "claude", "r", "t").reason


def test_assign_refuses_a_full_person_and_only_the_manual_override_goes_over(ops, tickets):
    """At capacity is refused; the lead's manual override (and nothing else) may exceed it, and the audit row says so."""
    uid = ops("e", max_open=1)
    assert a.assign(tickets(), uid, "claude", "r", "t").ok
    second = tickets()
    assert "at capacity (1/1)" in a.assign(second, uid, "fallback", "r", "t").reason
    assert not a.assign(second, uid, "claude", "r", "t", allow_over_capacity=True).ok  # the flag alone is not enough
    assert a.assign(second, uid, "manual", "lead decision", "boss", allow_over_capacity=True).ok and _open(uid) == 2
    assert "over capacity 2/1" in db.query("SELECT outcome FROM audit_log WHERE ticket_id=? AND action='ticket_assigned'", (second,))[0]["outcome"]


def test_assigning_again_moves_the_ticket_and_audits_the_previous_assignee(ops, tickets):
    """A reassignment moves the ticket, frees the old person's slot and records who had it before."""
    first, second, tid = ops("f", max_open=1), ops("g", max_open=1), tickets()
    assert a.assign(tid, first, "claude", "r", "t").ok and a.assign(tid, second, "manual", "lead moved it", "boss").ok
    assert (_open(first), _open(second), _row(tid)["assigned_to"]) == (0, 1, second)
    detail = db.query("SELECT detail FROM audit_log WHERE ticket_id=? AND action='ticket_assigned' ORDER BY id DESC", (tid,))[0]["detail"]
    assert f"previous={first}" in detail
    assert a.assign(tid, second, "manual", "same person again", "boss").ok  # its own slot does not count against it


# ------------------------------------------------------------------ the last free slot

@pytest.mark.parametrize("round_", range(4))
def test_two_assigns_for_the_last_slot_let_exactly_one_win(ops, tickets, round_):
    """Two calls race for a person's only free slot: one succeeds, one is refused, and the count stays at the maximum."""
    uid = ops("race", max_open=1)
    t1, t2 = tickets(), tickets()
    barrier, results = threading.Barrier(2), []

    def go(tid):
        """Waits for the others, then tries to assign the ticket."""
        barrier.wait()
        results.append(a.assign(tid, uid, "claude", "race", "tester"))

    threads = [threading.Thread(target=go, args=(t,)) for t in (t1, t2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(r.ok for r in results) == [False, True] and _open(uid) == 1
    assert any("at capacity" in r.reason for r in results)


def test_many_simultaneous_assigns_never_pass_the_capacity(ops, tickets):
    """Six calls race for two free slots: exactly two win."""
    uid = ops("many", max_open=2)
    ids, barrier, results = [tickets() for _ in range(6)], threading.Barrier(6), []

    def go(tid):
        """Waits for the others, then tries to assign the ticket."""
        barrier.wait()
        results.append(a.assign(tid, uid, "claude", "race", "tester"))

    threads = [threading.Thread(target=go, args=(t,)) for t in ids]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sum(r.ok for r in results) == 2 and _open(uid) == 2


# ------------------------------------------------------------------ Needs a lead

def test_needs_a_lead_leaves_the_ticket_unassigned_with_a_reason_and_an_audit_row(ops, tickets):
    """The ticket keeps its status; assigned_to is empty, the source is needs_lead, and the lead can see why."""
    uid, tid = ops("h"), tickets()
    assert a.assign(tid, uid, "claude", "first", "t").ok
    assert a.mark_needs_lead(tid, "no specialist for billing has free capacity", "tester")
    row = _row(tid)
    assert (row["assigned_to"], row["assignment_source"], row["assigned_at"], row["status"]) == (None, "needs_lead", None, "new")
    assert row["assignment_reason"] == "no specialist for billing has free capacity"
    assert db.query("SELECT actor FROM audit_log WHERE ticket_id=? AND action='needs_lead'", (tid,))[0]["actor"] == "tester"
    assert not a.mark_needs_lead(99999999, "x", "tester")


# ------------------------------------------------------------------ continuity

def test_continuity_counts_only_a_resolved_assigned_ticket_of_the_same_customer(ops, tickets):
    """The similar ticket's resolver is returned only when it is resolved, assigned and the customer's own."""
    uid = ops("i")
    done = tickets(status="resolved")
    db.execute("UPDATE tickets SET assigned_to=? WHERE id=?", (uid, done))
    assert a.continuity_resolver(done, CUSTOMER) == uid
    assert a.continuity_resolver(done, CUSTOMER.upper()) == uid
    assert a.continuity_resolver(done, "someone.else@example.com") is None  # another customer's ticket is ignored
    open_one = tickets(status="triaged")
    db.execute("UPDATE tickets SET assigned_to=? WHERE id=?", (uid, open_one))
    assert a.continuity_resolver(open_one, CUSTOMER) is None
    assert a.continuity_resolver(None, CUSTOMER) is None and a.continuity_resolver(99999999, CUSTOMER) is None


# ------------------------------------------------------------------ schema and seed

def test_the_database_refuses_bad_expertise_levels_categories_and_sources(ops, tickets):
    """The CHECK constraints stop values the code never writes."""
    uid, tid = ops("j"), tickets()
    for sql, params in [("INSERT ops_expertise (user_id, category, level) VALUES (?, 'shipping', 'expert')", (uid,)),
                        ("INSERT ops_expertise (user_id, category, level) VALUES (?, 'sales', 'main')", (uid,)),
                        ("UPDATE tickets SET assignment_source='human' WHERE id=?", (tid,)),
                        ("UPDATE ops_profiles SET max_open=0 WHERE user_id=?", (uid,))]:
        with pytest.raises(pyodbc.Error):
            db.execute(sql, params)


def test_the_seed_gives_the_five_ops_users_the_expertise_and_capacity_in_the_brief():
    """Anita, Rahul, Meera, Vikram and Sara match the brief's table."""
    roster = {p.username: p for p in a.load_roster()}
    expected = {"anita.ops": (8, {"billing"}, {"account"}), "rahul.ops": (8, {"technical"}, {"account"}),
                "meera.ops": (8, {"account"}, {"technical"}), "vikram.ops": (8, {"shipping"}, {"billing"}),
                "sara.lead": (5, {"other"}, {"billing", "account", "shipping", "technical"})}
    for name, (cap, main, also) in expected.items():
        p = roster[name]
        assert (p.max_open, set(p.main), set(p.also), p.active) == (cap, main, also, True)
    assert roster["sara.lead"].role == "ops_lead"


def test_the_seed_has_one_to_three_past_tickets_per_customer_and_removed_the_old_twelve():
    """Each demo customer has history, resolved tickets name an ops user, and the old example.com tickets are gone."""
    for email in ("priya@northwind.example", "tom@tailspin.example", "lena@fabrikam.example", "arjun@contoso.example", "maria@adatum.example"):
        rows = db.query("SELECT status, assigned_to, assignment_source FROM tickets WHERE customer_email=?", (email,))
        assert 1 <= len(rows) <= 3, email
        assert all(r["assigned_to"] and r["assignment_source"] == "manual" for r in rows if r["status"] == "resolved")
    assert db.query("SELECT COUNT(*) AS n FROM tickets WHERE customer_email='ana@example.com' AND subject='Refund for my order'")[0]["n"] == 0
    assert db.query("SELECT COUNT(*) AS n FROM documents")[0]["n"] >= 10


# ------------------------------------------------------------------ the reseed must never delete real tickets

OLD_EMAIL, OLD_SUBJECT = "ana@example.com", "Refund for my order"
OLD_BODY = "I bought the pro plan 12 days ago and it does not fit our needs. Can I get my money back?"


def _ticket_ids():
    """Returns the set of all ticket ids."""
    return {r["id"] for r in db.query("SELECT id FROM tickets")}


def test_a_reseed_removes_an_untouched_old_demo_ticket_but_keeps_every_other_ticket(make_ticket, ops):
    """Only a ticket matching an old demo row on email, subject and body, with no work on it, is removed."""
    old = make_ticket(OLD_SUBJECT, OLD_BODY, OLD_EMAIL)
    same_name_other_body = make_ticket(OLD_SUBJECT, "A different message typed in the app", OLD_EMAIL)
    other_email = make_ticket(OLD_SUBJECT, OLD_BODY, "real.customer@example.com")
    spaced = make_ticket(OLD_SUBJECT + " ", OLD_BODY, OLD_EMAIL)
    recased = make_ticket(OLD_SUBJECT.lower(), OLD_BODY, OLD_EMAIL)
    exact_with_reply = make_ticket(OLD_SUBJECT, OLD_BODY, OLD_EMAIL)
    db.execute("INSERT replies (ticket_id, draft) VALUES (?, 'draft')", (exact_with_reply,))
    exact_assigned = make_ticket(OLD_SUBJECT, OLD_BODY, OLD_EMAIL)
    uid = ops("seedkeep")
    db.execute("UPDATE tickets SET assigned_to=? WHERE id=?", (uid, exact_assigned))
    before = _ticket_ids()
    migrate.run(seed=True)
    left = _ticket_ids()
    assert before - left == {old}  # nothing else disappeared
    assert {same_name_other_body, other_email, spaced, recased, exact_with_reply, exact_assigned} <= left
