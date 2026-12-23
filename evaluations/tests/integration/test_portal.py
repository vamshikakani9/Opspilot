"""Customer portal (BR-22): own-ticket shapes, hidden fields, ownership, creating tickets, the daily limit, the ops
customer dropdown and migration 011. Real test database, scripted fake Claude."""
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pyodbc
import pytest

from app import auth, cost_cap, db, main
from helpers import PNG, FakeClient, message, signed_in_client, text_pdf, tool_use
from llm import client as llm_client

A_EMAIL, B_EMAIL = "zz_portal_a@example.com", "zz_portal_b@example.com"
LIST_KEYS = {"id", "subject", "stage", "status", "team", "has_reply", "can_confirm", "created_at", "updated_at"}
DETAIL_KEYS = LIST_KEYS | {"body", "timeline", "replies", "attachments", "can_reopen", "notes", "pending_message", "closes_in_seconds", "closed_after_seconds", "plan_card", "address_card", "invoice_card"}
HIDDEN_MARKERS = ["ZZAUTOREPLYTEXT", "ZZAUTOCHECKS", "ZZAUTOSOURCE", "ZZAUTOREASON", "ZZSUMMARYMARK", "ZZREASONMARK", "ZZPENDINGMARK", "ZZREJECTEDMARK", "anita.ops", "Anita Rao", "urgent", "negative"]
HIDDEN_KEYS = ["priority", "category", "sentiment", "summary", "assigned_to", "assignment_reason", "assignment_source", "similar_ticket_id",
               "draft", "reviewer", "customer_email", "security_flags", "created_via", "customer_user_id", "steps",
               "auto_reply_text", "auto_reply_checks", "auto_reply_confidence", "auto_reply_sources", "auto_reply_state", "auto_reply_reason",
               "auto_reply_model", "auto_reply_prompt", "auto_reply_at", "intent", "intent_confidence", "is_english", "injection_suspected"]
ANALYSIS = {"category": "billing", "priority": "high", "sentiment": "negative", "summary": "Charged twice.",
            "similar_ticket_id": None, "assignee": None, "reason": "Rule based."}


@pytest.fixture
def people(test_users, side_effect_cleanup):
    """Gives the test customer an email, adds a second customer, and removes both customers' tickets afterwards."""
    a = test_users["customer"]
    db.execute("UPDATE users SET email=? WHERE id=?", (A_EMAIL, a["id"]))
    b_id = db.execute("INSERT users (username, display_name, password_hash, role, email) VALUES ('zz_portal_b', 'Bea Portal', ?, 'customer', ?)",
                      (auth.hash_password("x"), B_EMAIL))
    yield {"a": a, "b": {"id": b_id, "username": "zz_portal_b", "role": "customer"}}
    for uid in (a["id"], b_id):
        for t in db.query("SELECT id FROM tickets WHERE customer_user_id=?", (uid,)):
            db.execute("DELETE FROM outbox WHERE ticket_id=?", (t["id"],))
            db.execute("DELETE FROM replies WHERE ticket_id=?", (t["id"],))
            db.execute("DELETE FROM tickets WHERE id=?", (t["id"],))
    db.execute("DELETE FROM tickets WHERE customer_email IN (?,?)", (A_EMAIL, B_EMAIL))
    db.execute("DELETE FROM users WHERE id=?", (b_id,))
    db.execute("UPDATE users SET email=NULL WHERE id=?", (a["id"],))


@pytest.fixture
def a_api(people):
    """A client signed in as customer A."""
    return signed_in_client(people["a"])


@pytest.fixture
def b_api(people):
    """A client signed in as customer B."""
    return signed_in_client(people["b"])


def _ticket(owner, email, **cols):
    """Inserts a ticket owned by a customer account with the given extra columns; returns its id."""
    tid = db.execute("INSERT tickets (customer_email, subject, body, customer_user_id) VALUES (?,?,?,?)",
                     (email, cols.pop("subject", "Charged twice"), cols.pop("body", "I was charged twice for invoice INV-1."), owner["id"]))
    for k, v in cols.items():
        db.execute(f"UPDATE tickets SET {k}=? WHERE id=?", (v, tid))
    return tid


def _user_id(username):
    """Looks up a seeded ops user's id."""
    return db.query("SELECT id FROM users WHERE username=?", (username,))[0]["id"]


def _reply(tid, draft, status, reviewer=None):
    """Inserts a reply with the given status; a sent one gets a decision time."""
    db.execute("INSERT replies (ticket_id, draft, status, reviewer, decided_at) VALUES (?,?,?,?,?)",
               (tid, draft, status, reviewer, datetime.now(UTC).replace(tzinfo=None) if status == "sent" else None))


def _analysed_ticket(people):
    """A ticket with everything internal filled in: analysis, assignee and reason, three kinds of draft and a sent reply."""
    tid = _ticket(people["a"], A_EMAIL, category="billing", priority="urgent", sentiment="negative", summary="ZZSUMMARYMARK",
                  status="drafted", assigned_to=_user_id("anita.ops"), assignment_reason="ZZREASONMARK", assignment_source="claude",
                  assigned_at=datetime.now(UTC).replace(tzinfo=None))
    _reply(tid, "ZZPENDINGMARK", "pending")
    _reply(tid, "ZZREJECTEDMARK", "rejected", "anita.ops")
    _reply(tid, "Your refund is on the way.", "sent", "anita.ops")
    return tid


# ------------------------------------------------------------------ hidden fields

def _with_auto_reply(tid):
    """Fills every BR-24 column of a ticket with a marker value, to prove none of it can reach the customer."""
    db.execute("UPDATE tickets SET intent='informational', intent_confidence=0.91, is_english=1, injection_suspected=0, auto_reply_state='eligible', "
               "auto_reply_reason='ZZAUTOREASON', auto_reply_checks='[{\"text\": \"ZZAUTOCHECKS\"}]', auto_reply_text='ZZAUTOREPLYTEXT', "
               "auto_reply_sources='[{\"title\": \"ZZAUTOSOURCE\"}]', auto_reply_confidence=0.91, auto_reply_model='m', auto_reply_prompt='p', "
               "auto_reply_at=SYSUTCDATETIME() WHERE id=?", (tid,))


def test_list_and_detail_have_exactly_the_allowed_fields(people, a_api):
    """The responses carry a fixed set of keys: nothing else can slip in through a column added later."""
    tid = _analysed_ticket(people)
    _with_auto_reply(tid)
    (item,) = a_api.get("/api/portal/tickets").json()
    detail = a_api.get(f"/api/portal/tickets/{tid}").json()
    assert set(item) == LIST_KEYS and set(detail) == DETAIL_KEYS
    assert all(set(r) == {"text", "sent_at", "by_ai", "ai_note"} for r in detail["replies"])
    assert all(set(s) == {"label", "at"} for s in detail["timeline"])


def test_no_internal_value_or_key_reaches_the_customer(people, a_api):
    """Priority, analysis, assignee, reasons, drafts, reviewer names and the raw status never appear, as values or key names."""
    tid = _analysed_ticket(people)
    _with_auto_reply(tid)
    texts = [a_api.get("/api/portal/tickets").text, a_api.get(f"/api/portal/tickets/{tid}").text]
    for text in texts:
        for marker in HIDDEN_MARKERS:
            assert marker not in text, marker
        for key in HIDDEN_KEYS:
            assert f'"{key}"' not in text, key
        assert '"drafted"' not in text and "triaged" not in text
    detail = json.loads(texts[1])
    assert [r["text"] for r in detail["replies"]] == ["Your refund is on the way."]


def test_a_freshly_created_ticket_response_has_the_same_shape(a_api, monkeypatch):
    """The create response is the detail shape, so it hides the same things."""
    monkeypatch.setattr(main, "AUTO_TRIAGE", False)
    r = a_api.post("/api/portal/tickets", data={"subject": "Hello there", "body": "My invoice looks wrong this month."})
    assert r.status_code == 201 and set(r.json()) == DETAIL_KEYS


# ------------------------------------------------------------------ ownership

def test_customers_only_see_their_own_tickets_and_files(people, a_api, b_api):
    """B's ticket and file are a 404 for A (the same answer as a missing id) and a normal read for B."""
    mine = _ticket(people["a"], A_EMAIL)
    theirs = _ticket(people["b"], B_EMAIL, subject="B's private ticket")
    db.execute("INSERT ticket_attachments (ticket_id, filename, kind, media_type, size_bytes, data, allow_ai, added_by) VALUES (?,?,?,?,?,?,0,'x')",
               (theirs, "b.png", "image", "image/png", len(PNG), PNG))
    aid = db.query("SELECT id FROM ticket_attachments WHERE ticket_id=?", (theirs,))[0]["id"]
    assert [t["id"] for t in a_api.get("/api/portal/tickets").json()] == [mine]
    assert [t["id"] for t in b_api.get("/api/portal/tickets").json()] == [theirs]
    for path in (f"/api/portal/tickets/{theirs}", f"/api/portal/attachments/{aid}"):
        miss = a_api.get(path.rsplit("/", 1)[0] + "/999999999")
        r = a_api.get(path)
        assert r.status_code == 404 and r.status_code == miss.status_code
    assert b_api.get(f"/api/portal/tickets/{theirs}").status_code == 200
    got = b_api.get(f"/api/portal/attachments/{aid}")
    assert got.status_code == 200 and got.content == PNG and got.headers["x-content-type-options"] == "nosniff"
    assert b_api.get(f"/api/portal/tickets/{mine}").status_code == 404


def test_the_ticket_detail_lists_the_customers_own_file_names_only(people, a_api):
    """File names and sizes are shown; their bytes and the consent flag are not."""
    tid = _ticket(people["a"], A_EMAIL)
    db.execute("INSERT ticket_attachments (ticket_id, filename, kind, media_type, size_bytes, data, allow_ai, added_by) VALUES (?,?,?,?,?,?,1,'x')",
               (tid, "shot.png", "image", "image/png", len(PNG), PNG))
    (f,) = a_api.get(f"/api/portal/tickets/{tid}").json()["attachments"]
    assert set(f) == {"id", "filename", "kind", "size_bytes"} and f["filename"] == "shot.png"


def test_ops_users_cannot_use_the_portal(api, lead_api):
    """A specialist and the lead get 403 on every portal read."""
    for client in (api, lead_api):
        assert client.get("/api/portal/tickets").status_code == 403
        assert client.get("/api/portal/tickets/1").status_code == 403


# ------------------------------------------------------------------ stages and team labels

@pytest.mark.parametrize("cols,sent,stage,label", [
    ({}, False, 1, "Received"),
    ({"assigned_at": "now"}, False, 2, "With our team"),
    ({"assigned_at": "now", "status": "drafted"}, False, 2, "With our team"),            # a pending draft is not shown as progress
    ({"assigned_at": "now", "status": "waiting_customer", "waiting_since": "now"}, True, 3, "Replied: waiting for you"),
    ({"assigned_at": "now", "status": "resolved", "resolved_at": "now", "resolved_by": "customer"}, True, 4, "Solved"),
    ({"assigned_at": "now", "status": "resolved", "resolved_at": "now", "resolved_by": "auto_close", "waiting_since": "now"}, True, 4, "Closed"),
    ({"status": "resolved", "resolved_at": "now"}, False, 4, "Solved"),                  # resolved by hand, no reply
    ({"assigned_at": "now", "assignment_source": "claude", "status": "triaged"}, True, 2, "With our team"),  # reopened after a reply
    ({"assignment_source": "needs_lead"}, False, 1, "Received"),                         # waiting for a lead still reads as Received
], ids=["new", "assigned", "pending draft", "waiting", "solved", "closed", "resolved no reply", "reopened", "needs a lead"])
def test_the_stage_and_status_word_come_from_the_status_and_times(cols, sent, stage, label, people, a_api):
    """Received, With our team, Replied: waiting for you, Solved and Closed come from the status, who resolved it and the times."""
    now = datetime.now(UTC).replace(tzinfo=None)
    tid = _ticket(people["a"], A_EMAIL, **{k: now if v == "now" else v for k, v in cols.items()})
    if sent:
        _reply(tid, "Done.", "sent", "anita.ops")
    d = a_api.get(f"/api/portal/tickets/{tid}").json()
    assert d["stage"] == stage and d["status"] == label
    assert [bool(s["at"]) for s in d["timeline"]][0] is True and d["updated_at"] >= d["created_at"]


@pytest.mark.parametrize("category,team", [(None, "Support team"), ("billing", "Billing team"), ("account", "Account team"),
                                            ("shipping", "Shipping team"), ("technical", "Technical team"), ("other", "Support team")])
def test_the_team_label_is_coarse(category, team, people, a_api):
    """Only the mapped team name is shown, and 'Support team' before analysis and for other."""
    tid = _ticket(people["a"], A_EMAIL, **({"category": category} if category else {}))
    assert a_api.get(f"/api/portal/tickets/{tid}").json()["team"] == team


# ------------------------------------------------------------------ raising a ticket

def _post(client, files=None, allow_ai=False, **fields):
    """Posts the portal form (multipart) with sensible defaults."""
    data = {"subject": "Charged twice", "body": "I was charged twice for invoice INV-20931.", **fields}
    if allow_ai:
        data["allow_ai"] = "true"
    return client.post("/api/portal/tickets", data=data, files=files or None)


def _count(uid):
    """Counts a customer's tickets."""
    return db.query("SELECT COUNT(*) AS n FROM tickets WHERE customer_user_id=?", (uid,))[0]["n"]


def test_a_ticket_uses_the_customers_own_email_and_is_linked_and_audited(people, a_api, monkeypatch):
    """A typed email field is ignored; the row is linked to the account, created_via portal, audited under the username."""
    monkeypatch.setattr(main, "AUTO_TRIAGE", False)
    r = _post(a_api, customer_email="someone.else@example.com")
    tid = r.json()["id"]
    row = db.query("SELECT customer_email, customer_user_id, created_via, status FROM tickets WHERE id=?", (tid,))[0]
    assert (row["customer_email"], row["customer_user_id"], row["created_via"], row["status"]) == (A_EMAIL, people["a"]["id"], "portal", "new")
    audit = db.query("SELECT actor, detail FROM audit_log WHERE ticket_id=? AND action='ticket_created'", (tid,))
    assert audit == [{"actor": "zz_test_customer", "detail": f"ticket={tid} via=portal"}]


def test_a_portal_ticket_is_analysed_and_assigned_like_any_other(people, a_api, monkeypatch):
    """The Step 3 pipeline runs: category stored, an ops user assigned, status triaged, nothing about it shown to the customer."""
    monkeypatch.setattr(main, "AUTO_TRIAGE", True)
    monkeypatch.setattr(main, "HAS_API_KEY", True)
    monkeypatch.setattr(llm_client, "client", FakeClient(message(tool_use("record_triage", ANALYSIS))))
    tid = _post(a_api).json()["id"]
    row = db.query("SELECT status, category, assigned_to, assignment_source FROM tickets WHERE id=?", (tid,))[0]
    assert row["status"] == "triaged" and row["category"] == "billing" and row["assigned_to"] and row["assignment_source"] in ("claude", "fallback")
    d = a_api.get(f"/api/portal/tickets/{tid}").json()
    assert d["team"] == "Billing team" and d["stage"] == 2


@pytest.mark.parametrize("why", ["no key", "cap"])
def test_without_a_key_or_over_the_cap_the_ticket_is_saved_and_waits_for_a_lead(why, people, a_api, monkeypatch):
    """No Claude call is made; the ticket exists and is Needs a lead, and the customer just sees Received."""
    monkeypatch.setattr(main, "AUTO_TRIAGE", True)
    monkeypatch.setattr(main, "HAS_API_KEY", why != "no key")
    monkeypatch.setattr(cost_cap, "reached", lambda: True)
    fake = FakeClient(message(tool_use("record_triage", ANALYSIS)))
    monkeypatch.setattr(llm_client, "client", fake)
    tid = _post(a_api).json()["id"]
    row = db.query("SELECT assigned_to, assignment_source FROM tickets WHERE id=?", (tid,))[0]
    assert fake.calls == [] and row["assigned_to"] is None and row["assignment_source"] == "needs_lead"
    assert a_api.get(f"/api/portal/tickets/{tid}").json()["status"] == "Received"


@pytest.mark.parametrize("consent", [False, True])
def test_claude_sees_a_file_only_when_the_customer_ticked_the_box(consent, people, a_api, monkeypatch):
    """Consent unticked: the file is stored but the request has no image. Ticked: the image goes along."""
    monkeypatch.setattr(main, "AUTO_TRIAGE", True)
    monkeypatch.setattr(main, "HAS_API_KEY", True)
    fake = FakeClient(message(tool_use("record_triage", ANALYSIS)))
    monkeypatch.setattr(llm_client, "client", fake)
    r = _post(a_api, files=[("files", ("shot.png", PNG, "image/png"))], allow_ai=consent)
    assert r.status_code == 201 and [f["filename"] for f in r.json()["attachments"]] == ["shot.png"]
    content = fake.calls[0]["messages"][0]["content"]
    assert (isinstance(content, list) and any(b["type"] == "image" for b in content)) is consent
    assert db.query("SELECT allow_ai FROM ticket_attachments WHERE ticket_id=?", (r.json()["id"],))[0]["allow_ai"] == (1 if consent else 0)


def test_a_bad_file_or_a_sixth_file_refuses_the_whole_request(people, a_api, monkeypatch):
    """Nothing is saved when any file is refused (wrong type, too many)."""
    monkeypatch.setattr(main, "AUTO_TRIAGE", False)
    assert _post(a_api, files=[("files", ("a.png", PNG, "image/png")), ("files", ("notes.txt", b"hello", "text/plain"))]).status_code == 422
    six = [("files", (f"{i}.png", PNG, "image/png")) for i in range(6)]
    assert _post(a_api, files=six).status_code == 422
    assert _count(people["a"]["id"]) == 0
    assert _post(a_api, files=[("files", ("ok.pdf", text_pdf("hello"), "application/pdf"))]).status_code == 201


@pytest.mark.parametrize("fields", [{"subject": "   "}, {"subject": "x" * 121}, {"body": "short"}, {"body": "y" * 4001}],
                         ids=["blank subject", "long subject", "short message", "long message"])
def test_the_text_limits_match_the_form(fields, people, a_api, monkeypatch):
    """The server enforces the same limits as the page (subject up to 120, message 10 to 4000) with a friendly message."""
    monkeypatch.setattr(main, "AUTO_TRIAGE", False)
    r = _post(a_api, **fields)
    assert r.status_code == 422 and isinstance(r.json()["detail"], str) and _count(people["a"]["id"]) == 0


def test_an_account_without_an_email_cannot_raise_a_ticket(people, a_api):
    """A clear 409 instead of a ticket nobody can be reached about."""
    db.execute("UPDATE users SET email=NULL WHERE id=?", (people["a"]["id"],))
    assert _post(a_api).status_code == 409


# ------------------------------------------------------------------ the daily limit

def test_the_eleventh_ticket_of_the_day_is_refused_with_the_reset_time(people, a_api, b_api, monkeypatch):
    """10 are accepted, the 11th gets 429 with resets_at at the next 00:00 UTC and nothing is saved; B is unaffected."""
    monkeypatch.setattr(main, "AUTO_TRIAGE", False)
    assert [_post(a_api).status_code for _ in range(10)] == [201] * 10
    r = _post(a_api)
    assert r.status_code == 429 and "limit of 10" in r.json()["detail"] and _count(people["a"]["id"]) == 10
    reset = datetime.fromisoformat(r.json()["resets_at"].replace("Z", "+00:00"))
    now = datetime.now(UTC)
    assert reset.hour == reset.minute == 0 and now < reset <= now + timedelta(days=1)
    assert _post(b_api).status_code == 201


def test_the_limit_route_reports_what_is_left_today(people, a_api, b_api, monkeypatch):
    """Remaining drops with each portal ticket, ignores ops-made and other customers' tickets, and gives the reset time."""
    monkeypatch.setattr(main, "AUTO_TRIAGE", False)
    first = a_api.get("/api/portal/limit").json()
    assert first["limit"] == 10 and first["remaining"] == 10 and first["resets_at"].endswith("Z")
    _ticket(people["a"], A_EMAIL)
    _post(b_api)
    for _ in range(3):
        _post(a_api)
    assert a_api.get("/api/portal/limit").json()["remaining"] == 7


def test_tickets_ops_created_for_a_customer_do_not_use_up_their_limit(people, a_api, monkeypatch):
    """Ten ops-created tickets leave the customer's own ten untouched."""
    monkeypatch.setattr(main, "AUTO_TRIAGE", False)
    for i in range(10):
        _ticket(people["a"], A_EMAIL, subject=f"ops made {i}")
    assert _post(a_api).status_code == 201


def test_parallel_requests_cannot_get_past_the_limit(people, monkeypatch):
    """12 requests at once: exactly 10 are created."""
    monkeypatch.setattr(main, "AUTO_TRIAGE", False)
    barrier = threading.Barrier(12)

    def go(_):
        """Waits for the others, then posts one ticket and returns the status."""
        client = signed_in_client(people["a"])
        barrier.wait()
        return _post(client).status_code
    with ThreadPoolExecutor(12) as pool:
        codes = list(pool.map(go, range(12)))
    assert sorted(codes) == [201] * 10 + [429] * 2 and _count(people["a"]["id"]) == 10


# ------------------------------------------------------------------ the ops side

def test_ops_can_list_customer_accounts_and_inactive_ones_are_left_out(people, api):
    """The dropdown source lists active customers with their email, and no ops users."""
    got = {c["email"]: c for c in api.get("/api/customers").json()}
    assert got[B_EMAIL]["display_name"] == "Bea Portal" and set(got[B_EMAIL]) == {"id", "display_name", "email"}
    assert not any(c["display_name"] in ("Anita Rao", "Sara Thomas") for c in got.values())
    db.execute("UPDATE users SET is_active=0 WHERE id=?", (people["b"]["id"],))
    assert B_EMAIL not in {c["email"] for c in api.get("/api/customers").json()}


def _ops_create(api, **fields):
    """Creates a ticket through the ops route with analysis off."""
    return api.post("/api/tickets", json={"subject": "Ops made", "body": "Created by the team.", **fields})


def test_an_ops_ticket_for_a_chosen_account_uses_its_email_and_is_linked(people, api, monkeypatch):
    """The account's email wins over anything typed; the ticket is linked and marked created by ops."""
    monkeypatch.setattr(main, "AUTO_TRIAGE", False)
    t = _ops_create(api, customer_user_id=people["b"]["id"], customer_email="typed@example.com").json()
    row = db.query("SELECT customer_email, customer_user_id, created_via FROM tickets WHERE id=?", (t["id"],))[0]
    assert (row["customer_email"], row["customer_user_id"], row["created_via"]) == (B_EMAIL, people["b"]["id"], "ops")


def test_a_typed_email_that_matches_an_account_is_linked_and_others_are_not(people, api, monkeypatch):
    """So the customer can see a ticket made for their address; an unknown address stays unlinked."""
    monkeypatch.setattr(main, "AUTO_TRIAGE", False)
    linked = _ops_create(api, customer_email=B_EMAIL.upper()).json()["id"]
    plain = _ops_create(api, customer_email="zz_nobody@example.com").json()["id"]
    got = {r["id"]: r["customer_user_id"] for r in db.query("SELECT id, customer_user_id FROM tickets WHERE id IN (?,?)", (linked, plain))}
    assert got == {linked: people["b"]["id"], plain: None}
    db.execute("DELETE FROM tickets WHERE id IN (?,?)", (linked, plain))


@pytest.mark.parametrize("fields", [{}, {"customer_user_id": 1}, {"customer_user_id": 999999999}], ids=["neither", "an ops user", "no such account"])
def test_an_ops_ticket_needs_a_real_customer_account_or_an_email(fields, api, monkeypatch):
    """Missing, non-customer and unknown account ids are refused before anything is saved."""
    monkeypatch.setattr(main, "AUTO_TRIAGE", False)
    before = db.query("SELECT COUNT(*) AS n FROM tickets")[0]["n"]
    ops_id = _user_id("anita.ops")
    r = _ops_create(api, **({"customer_user_id": ops_id} if fields.get("customer_user_id") == 1 else fields))
    assert r.status_code == 422 and db.query("SELECT COUNT(*) AS n FROM tickets")[0]["n"] == before


# ------------------------------------------------------------------ migration 011 and the seed

def test_migration_011_adds_the_columns_with_safe_defaults(people):
    """created_via defaults to ops, customer_user_id to nothing, and two customers cannot share an email."""
    tid = db.execute("INSERT tickets (customer_email, subject, body) VALUES ('zz_portal_def@example.com','s','b')")
    row = db.query("SELECT customer_user_id, created_via FROM tickets WHERE id=?", (tid,))[0]
    db.execute("DELETE FROM tickets WHERE id=?", (tid,))
    assert row == {"customer_user_id": None, "created_via": "ops"}
    with pytest.raises(pyodbc.IntegrityError):
        db.execute("INSERT users (username, display_name, password_hash, role, email) VALUES ('zz_portal_dup','Dup','x','customer',?)", (B_EMAIL.upper(),))
    with pytest.raises(pyodbc.IntegrityError):
        db.execute("INSERT tickets (customer_email, subject, body, created_via) VALUES ('x@example.com','s','b','phone')")


def test_the_backfill_links_only_customer_accounts_by_email(people):
    """Running the migration's UPDATE links a ticket to the customer with the same email (any case), never to an ops user."""
    sql = Path(__file__).parents[3].joinpath("db", "migrations", "011_customer_portal.sql").read_text(encoding="utf-8")
    update = next(b for b in re.split(r"^GO\s*$", sql, flags=re.M) if "UPDATE t SET customer_user_id" in b)
    update = "\n".join(line for line in update.splitlines() if not line.strip().startswith("--"))
    ops_email = "zz_portal_ops@example.com"
    db.execute("UPDATE users SET email=? WHERE id=?", (ops_email, _user_id("anita.ops")))
    try:
        mine = db.execute("INSERT tickets (customer_email, subject, body) VALUES (?,'s','b')", (B_EMAIL.upper(),))
        ops = db.execute("INSERT tickets (customer_email, subject, body) VALUES (?,'s','b')", (ops_email,))
        db.execute(update)
        got = {r["id"]: r["customer_user_id"] for r in db.query("SELECT id, customer_user_id FROM tickets WHERE id IN (?,?)", (mine, ops))}
        assert got == {mine: people["b"]["id"], ops: None}
    finally:
        db.execute("DELETE FROM tickets WHERE customer_email IN (?,?)", (B_EMAIL.upper(), ops_email))
        db.execute("UPDATE users SET email=NULL WHERE id=?", (_user_id("anita.ops"),))


def test_the_seeded_past_tickets_belong_to_their_customer_accounts():
    """Each demo customer's seeded history is linked to that account, so the portal shows it."""
    rows = db.query("SELECT u.username, COUNT(*) AS n FROM tickets t JOIN users u ON u.id = t.customer_user_id "
                    "WHERE u.username LIKE '%.cust' AND t.customer_email = u.email GROUP BY u.username")
    assert {r["username"] for r in rows} == {"priya.cust", "tom.cust", "lena.cust", "arjun.cust", "maria.cust"}
