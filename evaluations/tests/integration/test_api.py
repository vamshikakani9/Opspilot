"""Backend API against the real database (no Claude calls)."""
import pytest

from app import db, outbox
from helpers import own

SPECIALIST = "zz_test_specialist"  # the signed-in user of the `api` fixture, recorded as the actor
LEAD = "zz_test_lead"


def _reply(tid, draft="Draft reply"):
    own(tid)   # the signed-in specialist is the assignee, so they may decide the draft
    return db.execute("INSERT replies (ticket_id, draft) VALUES (?,?)", (tid, draft))


# ------------------------------------------------------------------ tickets
def test_list_tickets_includes_seed_data(api):
    r = api.get("/api/tickets")
    assert r.status_code == 200 and len(r.json()) >= 4


def test_unknown_ticket_is_404(api):
    assert api.get("/api/tickets/999999").status_code == 404


def test_create_ticket(api, side_effect_cleanup):
    r = api.post("/api/tickets", json={"customer_email": "new@example.com", "subject": "EVAL created", "body": "Help"})
    try:
        assert r.status_code == 201
        t = r.json()
        assert t["status"] == "new" and t["customer_email"] == "new@example.com"
        assert db.query("SELECT 1 AS x FROM audit_log WHERE action='ticket_created' AND detail=?", (f"ticket={t['id']}",))
    finally:
        db.execute("DELETE FROM tickets WHERE subject='EVAL created'")


@pytest.mark.parametrize("payload", [
    {"customer_email": "not-an-email", "subject": "s", "body": "b"},
    {"customer_email": "a@b.co", "subject": "", "body": "b"},
    {"customer_email": "a@b.co", "subject": "s", "body": ""},
    {"customer_email": "a@b.co", "subject": "s"},
    {"customer_email": "a@b.co", "subject": "s" * 301, "body": "b"},
])
def test_create_ticket_rejects_bad_input(api, payload):
    assert api.post("/api/tickets", json=payload).status_code == 422


def test_filter_tickets_by_status_and_text(api, make_ticket):
    tid = make_ticket("EVAL zebra crossing", "unique-needle-xyz")
    ids = [t["id"] for t in api.get("/api/tickets", params={"q": "unique-needle-xyz"}).json()]
    assert ids == [tid]
    assert tid in [t["id"] for t in api.get("/api/tickets", params={"status": "new"}).json()]
    assert tid not in [t["id"] for t in api.get("/api/tickets", params={"status": "resolved"}).json()]


def test_invalid_status_filter_is_422(api):
    assert api.get("/api/tickets", params={"status": "bogus"}).status_code == 422


def test_ticket_detail_includes_replies(api, make_ticket):
    tid = make_ticket()
    _reply(tid)
    body = api.get(f"/api/tickets/{tid}").json()
    assert len(body["replies"]) == 1 and body["replies"][0]["status"] == "pending"


# ----------------------------------------------------------------- approval
def test_approve_delivers_edited_draft_and_resolves_ticket(api, make_ticket):
    """Approving sends the edited text, records the signed-in user, and resolves the ticket."""
    tid = make_ticket("EVAL approve", "x")
    rid = _reply(tid)
    r = api.post(f"/api/replies/{rid}/approve", json={"edited_draft": "Edited by human"})
    assert r.status_code == 200 and r.json()["status"] == "sent"
    reply = db.query("SELECT * FROM replies WHERE id=?", (rid,))[0]
    assert reply["status"] == "sent" and reply["draft"] == "Edited by human" and reply["reviewer"] == SPECIALIST
    ticket = db.query("SELECT status, resolved_at FROM tickets WHERE id=?", (tid,))[0]
    assert ticket["status"] == "resolved" and ticket["resolved_at"] is not None
    sent = db.query("SELECT * FROM outbox WHERE reply_id=?", (rid,))[0]
    assert sent["status"] == "delivered" and sent["body"] == "Edited by human"
    assert sent["to_email"] == "eval@example.com" and sent["subject"] == "Re: EVAL approve"


def test_deciding_a_reply_needs_a_signed_in_ops_user(anon_api, customer_api, make_ticket):
    """Nobody signed in gets 401 and a customer gets 403; the draft stays pending."""
    rid = _reply(make_ticket())
    for client, code in ((anon_api, 401), (customer_api, 403)):
        assert client.post(f"/api/replies/{rid}/approve", json={}).status_code == code
        assert client.post(f"/api/replies/{rid}/reject", json={}).status_code == code
    assert db.query("SELECT status FROM replies WHERE id=?", (rid,))[0]["status"] == "pending"


def test_reply_cannot_be_decided_twice(api, make_ticket):
    rid = _reply(make_ticket())
    assert api.post(f"/api/replies/{rid}/approve", json={}).status_code == 200
    assert api.post(f"/api/replies/{rid}/approve", json={}).status_code == 409
    assert api.post(f"/api/replies/{rid}/reject", json={}).status_code == 409
    assert db.query("SELECT COUNT(*) AS n FROM outbox WHERE reply_id=?", (rid,))[0]["n"] == 1


def test_reject_sends_nothing_and_keeps_ticket_open(api, make_ticket):
    tid = make_ticket()
    rid = _reply(tid)
    assert api.post(f"/api/replies/{rid}/reject", json={}).json()["status"] == "rejected"
    assert db.query("SELECT status FROM tickets WHERE id=?", (tid,))[0]["status"] != "resolved"
    assert db.query("SELECT COUNT(*) AS n FROM outbox WHERE reply_id=?", (rid,))[0]["n"] == 0


def test_failed_delivery_leaves_reply_pending(api, make_ticket, monkeypatch):
    def boom(*a):
        raise ConnectionError("smtp down")
    monkeypatch.setitem(outbox.TRANSPORTS, "mock", boom)
    tid = make_ticket()
    rid = _reply(tid)
    r = api.post(f"/api/replies/{rid}/approve", json={})
    assert r.status_code == 502 and "smtp down" in r.json()["detail"]
    assert db.query("SELECT status FROM replies WHERE id=?", (rid,))[0]["status"] == "pending"
    assert db.query("SELECT status FROM tickets WHERE id=?", (tid,))[0]["status"] != "resolved"
    assert db.query("SELECT status FROM outbox WHERE reply_id=?", (rid,))[0]["status"] == "failed"


def test_unknown_transport_is_a_502_not_a_crash(api, make_ticket, monkeypatch):
    monkeypatch.setenv("OUTBOUND_TRANSPORT", "carrier-pigeon")
    rid = _reply(make_ticket())
    assert api.post(f"/api/replies/{rid}/approve", json={}).status_code == 502


def test_approval_is_audited_under_the_signed_in_user(api, make_ticket):
    """The approval's audit row names the signed-in user as the actor."""
    rid = _reply(make_ticket())
    api.post(f"/api/replies/{rid}/approve", json={})
    rows = db.query("SELECT * FROM audit_log WHERE action='reply_approved' AND detail=?", (f"reply={rid}",))
    assert rows and rows[0]["actor"] == SPECIALIST


def test_unknown_reply_is_404(api):
    assert api.post("/api/replies/999999/approve", json={}).status_code == 404


# ---------------------------------------------------------------- documents
def test_document_lifecycle(lead_api, side_effect_cleanup):
    r = lead_api.post("/api/documents", json={"title": "EVAL doc", "content": "Warranty lasts 12 months."})
    assert r.status_code == 201
    did = r.json()["id"]
    try:
        assert did in [d["id"] for d in lead_api.get("/api/documents").json()]
        assert lead_api.delete(f"/api/documents/{did}").json() == {"deleted": did}
        assert did not in [d["id"] for d in lead_api.get("/api/documents").json()]
        assert lead_api.delete(f"/api/documents/{did}").status_code == 404
    finally:
        db.execute("DELETE FROM documents WHERE title='EVAL doc'")


def test_document_upload_creates_a_searchable_document_and_audits_it(lead_api, side_effect_cleanup):
    r = lead_api.post("/api/documents/upload", files={"file": ("EVAL_warranty_terms.md", b"# Warranty\nLasts 12 months.", "text/markdown")})
    assert r.status_code == 201, r.text
    doc = r.json()
    try:
        assert doc["title"] == "EVAL warranty terms"
        assert "Lasts 12 months." in doc["content"]
        assert doc["id"] in [d["id"] for d in lead_api.get("/api/documents").json()]
        audit = db.query("SELECT TOP 1 detail FROM audit_log WHERE action='document_uploaded' ORDER BY id DESC")[0]["detail"]
        assert f"document={doc['id']}" in audit and "EVAL_warranty_terms.md" in audit
    finally:
        db.execute("DELETE FROM documents WHERE id=?", (doc["id"],))


def test_document_upload_uses_the_given_title(lead_api, side_effect_cleanup):
    r = lead_api.post("/api/documents/upload", data={"title": "  EVAL custom title "},
                 files={"file": ("x.txt", b"body text", "text/plain")})
    try:
        assert r.status_code == 201 and r.json()["title"] == "EVAL custom title"
    finally:
        db.execute("DELETE FROM documents WHERE title='EVAL custom title'")


@pytest.mark.parametrize("name,data,fragment", [
    ("virus.exe", b"MZ", "Unsupported file type"),
    ("empty.txt", b"   ", "No text found"),
    ("bin.txt", b"\x00\x01\x02", "binary"),
    ("broken.pdf", b"%PDF-1.4 nope", "PDF"),
])
def test_document_upload_rejects_bad_files_without_creating_anything(lead_api, name, data, fragment):
    before = len(lead_api.get("/api/documents").json())
    r = lead_api.post("/api/documents/upload", files={"file": (name, data)})
    assert r.status_code == 422 and fragment in r.json()["detail"]
    assert len(lead_api.get("/api/documents").json()) == before


def test_document_upload_requires_a_file(lead_api):
    assert lead_api.post("/api/documents/upload").status_code == 422


@pytest.mark.parametrize("payload", [{"title": "", "content": "c"}, {"title": "t", "content": ""}, {"title": "t"}])
def test_document_validation(lead_api, payload):
    assert lead_api.post("/api/documents", json=payload).status_code == 422


# ---------------------------------------------------------- audit and outbox
def test_audit_endpoint_filters_and_limits(lead_api, make_ticket):
    """The audit list filters by action and actor and rejects a limit outside 1 to 500."""
    rid = _reply(make_ticket())
    lead_api.post(f"/api/replies/{rid}/approve", json={})
    rows = lead_api.get("/api/audit", params={"action": "reply_approved", "limit": 5}).json()
    assert rows and len(rows) <= 5 and all("reply_approved" in r["action"] for r in rows)
    mine = lead_api.get("/api/audit", params={"actor": LEAD}).json()
    assert mine and all(r["actor"] == LEAD for r in mine)
    assert lead_api.get("/api/audit", params={"limit": 0}).status_code == 422
    assert lead_api.get("/api/audit", params={"limit": 501}).status_code == 422


def test_outbox_endpoint_lists_delivered_reply(api, make_ticket):
    rid = _reply(make_ticket())
    api.post(f"/api/replies/{rid}/approve", json={})
    assert rid in [m["reply_id"] for m in api.get("/api/outbox").json()]


def test_usage_summary_shape(lead_api):
    body = lead_api.get("/api/usage/summary?days=7").json()
    assert {"totals", "by_feature", "by_model", "daily", "recent_errors"} <= set(body)
    assert body["totals"]["requests"] >= 0
