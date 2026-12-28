"""The Analytics 'At a glance' endpoint: four read-only datasets from fixed queries run as the read-only database user."""
import re

import pyodbc
import pytest

from app import analytics_overview, db


def _get(lead_api):
    """Fetches the overview as the ops lead."""
    r = lead_api.get("/api/analytics/overview")
    assert r.status_code == 200
    return r.json()


def _count(rows, name):
    """Finds the count of a named row in an overview list."""
    return next(r["count"] for r in rows if r["name"] == name)


def test_it_needs_a_signed_in_ops_lead(anon_api, api, customer_api):
    """Not signed in is 401; a specialist and a customer are refused with 403."""
    assert anon_api.get("/api/analytics/overview").status_code == 401
    assert api.get("/api/analytics/overview").status_code == 403
    assert customer_api.get("/api/analytics/overview").status_code == 403


def test_it_returns_the_four_datasets(lead_api):
    """The body has categories, how tickets were handled, open per team member and seven days."""
    body = _get(lead_api)
    assert set(body) == {"total_tickets", "categories", "handled", "closed_without_reply", "open_by_member", "per_day", "photo_checks"}
    assert [h["name"] for h in body["handled"]] == ["Answered by AI", "Self-service", "Handled by a person"]
    assert {c["name"] for c in body["categories"]} <= set(analytics_overview.CATEGORIES)
    assert body["open_by_member"][-1]["name"] == "Unassigned"
    assert len(body["per_day"]) == 7 and [d["day"] for d in body["per_day"]] == sorted(d["day"] for d in body["per_day"])


def test_categories_count_by_plain_name(lead_api, make_ticket):
    """Tickets are counted per category with plain names; an empty or unknown category counts as Other."""
    before = _get(lead_api)
    for cat in ("billing", "billing", "shipping", None, "weird"):
        db.execute("UPDATE tickets SET category=? WHERE id=?", (cat, make_ticket()))
    after = _get(lead_api)
    assert _count(after["categories"], "Billing") - (_count(before["categories"], "Billing") if any(c["name"] == "Billing" for c in before["categories"]) else 0) == 2
    other_before = next((c["count"] for c in before["categories"] if c["name"] == "Other"), 0)
    assert _count(after["categories"], "Other") - other_before == 2
    assert after["total_tickets"] - before["total_tickets"] == 5


def test_how_tickets_were_handled(lead_api, make_ticket):
    """Self-service is an action ticket sent without a person; other automatic sends are AI; a person's are those with a sent human reply."""
    before = {h["name"]: h["count"] for h in _get(lead_api)["handled"]}
    shapes = [("order_status", "sent", "resolved"), ("password_reset", "sent", "resolved"), ("plan_change", "sent", "resolved"),
              ("address_change", "sent", "resolved"), ("invoice_resend", "sent", "waiting_customer"),   # self-service: 5
              ("none", "sent", "resolved"), (None, "sent", "resolved"),                                 # AI, incl. fixed off-topic replies: 2
              ("order_status", None, "resolved"), (None, None, "resolved"), (None, "blocked", "waiting_customer"),   # a person: 3
              (None, "blocked", "drafted")]                                                             # not answered: not counted
    for intent, state, status in shapes:
        tid = make_ticket()
        db.execute("UPDATE tickets SET action_intent=?, auto_reply_state=?, status=? WHERE id=?", (intent, state, status, tid))
        if state != "sent" and status in ("resolved", "waiting_customer"):   # the three "a person" shapes: a person's reply was sent
            db.execute("INSERT replies (ticket_id, draft, status, reviewer) VALUES (?, 'A person wrote this.', 'sent', 'test')", (tid,))
    after = {h["name"]: h["count"] for h in _get(lead_api)["handled"]}
    assert after["Self-service"] - before["Self-service"] == 5
    assert after["Answered by AI"] - before["Answered by AI"] == 2
    assert after["Handled by a person"] - before["Handled by a person"] == 3


def _reply(tid, status, source=None):
    """Adds one reply to a ticket with the given status and source (None is a person's own draft)."""
    db.execute("INSERT replies (ticket_id, draft, status, source, reviewer) VALUES (?, 'Reply text.', ?, ?, 'test')", (tid, status, source))


def test_a_person_count_needs_a_sent_human_reply_and_closed_without_reply_is_apart(lead_api, make_ticket):
    """Resolved tickets with no sent reply are not "Handled by a person": they are counted in closed_without_reply, which is not a chart bar."""
    before = _get(lead_api)
    person = {h["name"]: h["count"] for h in before["handled"]}["Handled by a person"]
    sent_human, sent_edited, never_sent, only_ai_reply, closed_plain = (make_ticket() for _ in range(5))
    for tid in (sent_human, sent_edited, never_sent, only_ai_reply, closed_plain):
        db.execute("UPDATE tickets SET status='resolved' WHERE id=?", (tid,))
    _reply(sent_human, "sent")
    _reply(sent_edited, "sent", "ai_edited")      # an AI draft a person edited and approved is a person's reply
    _reply(never_sent, "pending")
    _reply(never_sent, "rejected")
    _reply(never_sent, "failed")
    _reply(only_ai_reply, "sent", "ai")           # sent by the automatic job: not a person's, and it has no auto_reply_state here
    after = _get(lead_api)
    now = {h["name"]: h["count"] for h in after["handled"]}
    assert now["Handled by a person"] - person == 2
    assert after["closed_without_reply"] - before["closed_without_reply"] == 3


def test_closed_without_reply_is_not_a_bar_in_the_chart(lead_api, make_ticket):
    """The chart data keeps exactly its three bars in order whatever is closed; closed tickets never add to any of them."""
    before = _get(lead_api)
    tid = make_ticket()
    db.execute("UPDATE tickets SET status='resolved' WHERE id=?", (tid,))
    after = _get(lead_api)
    assert [h["name"] for h in after["handled"]] == ["Answered by AI", "Self-service", "Handled by a person"]
    assert after["handled"] == before["handled"] and after["closed_without_reply"] - before["closed_without_reply"] == 1


def test_open_tickets_per_member_use_names_and_unassigned(lead_api, make_ticket, test_users):
    """Open tickets are counted per named team member (resolved ones are not), with an Unassigned bar."""
    name = f"Test {next(k for k, u in test_users.items() if u['role'] == 'ops_specialist')}"
    before = _get(lead_api)["open_by_member"]
    mine, done, loose = make_ticket(), make_ticket(), make_ticket()
    spec = next(u["id"] for u in test_users.values() if u["role"] == "ops_specialist")
    db.execute("UPDATE tickets SET assigned_to=? WHERE id=?", (spec, mine))
    db.execute("UPDATE tickets SET assigned_to=?, status='resolved' WHERE id=?", (spec, done))
    after = _get(lead_api)["open_by_member"]
    assert _count(after, name) - _count(before, name) == 1
    assert _count(after, "Unassigned") - _count(before, "Unassigned") == 1
    assert loose


def test_tickets_per_day_show_every_day_with_zeros(lead_api, make_ticket):
    """Seven days are always listed, today last; a new ticket adds one to today and quiet days show 0."""
    before = _get(lead_api)["per_day"]
    make_ticket()
    after = _get(lead_api)["per_day"]
    assert len(after) == 7 and after[-1]["count"] - before[-1]["count"] == 1
    assert all(isinstance(d["count"], int) and d["count"] >= 0 for d in after)


def test_no_emails_or_secrets_in_the_response(lead_api, make_ticket):
    """The overview carries only names and counts: no email addresses and no secret fields."""
    make_ticket(email="private.person@example.com")
    text = lead_api.get("/api/analytics/overview").text
    assert "@" not in text and "password" not in text.lower() and "token" not in text.lower()


def test_the_endpoint_has_only_fixed_read_only_queries():
    """Every query is a plain SELECT with no write, DDL or exec words, and nothing takes user input."""
    forbidden = re.compile(r"\b(insert|update|delete|drop|alter|create|truncate|merge|exec|execute|grant|revoke|into)\b", re.I)
    for sql in analytics_overview.QUERIES:
        assert sql.lstrip().upper().startswith("SELECT") and not forbidden.search(sql) and ";" not in sql and "?" not in sql
        assert "email" not in sql.lower() and "audit_log" not in sql.lower()


def test_queries_run_as_the_read_only_user_and_fail_closed(monkeypatch):
    """The queries run under opspilot_ro (which cannot write) and nothing runs if that user is missing."""
    assert analytics_overview._run_all(("SELECT USER_NAME() AS u",))[0][0]["u"] == "opspilot_ro"
    with pytest.raises(pyodbc.Error):
        analytics_overview._run_all(("UPDATE tickets SET status='x' WHERE 1=0",))
    monkeypatch.setattr(analytics_overview, "RO_USER", "no_such_user_xyz")
    with pytest.raises(pyodbc.Error):
        analytics_overview._run_all(("SELECT 1 AS x",))
