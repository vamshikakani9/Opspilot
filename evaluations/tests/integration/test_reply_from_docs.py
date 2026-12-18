"""Use in a reply (BR-07): an Ask Docs answer becomes a pending draft on a ticket. Real database, no Claude calls."""
import json

import pytest

from app import db

ME = {"reviewer": "eval-reviewer"}


def _add(api, tid, draft="Annual plans can be refunded within 30 days.", **extra):
    """Posts a draft to a ticket and returns the response."""
    return api.post(f"/api/tickets/{tid}/replies", json={**ME, "draft": draft, **extra})


def _replies(tid):
    """Returns the ticket's reply rows."""
    return db.query("SELECT * FROM replies WHERE ticket_id=? ORDER BY id", (tid,))


@pytest.fixture
def doc_ids(side_effect_cleanup):
    """Two temporary documents, deleted after the test."""
    ids = [db.execute("INSERT documents (title, content) VALUES (?,?)", (f"EVAL doc {i}", "text")) for i in range(2)]
    yield ids
    for did in ids:
        db.execute("DELETE FROM documents WHERE id=?", (did,))


def test_the_text_becomes_a_pending_draft_and_the_ticket_is_marked_drafted(api, make_ticket):
    """A saved draft is pending with no reviewer yet, and the ticket moves to Draft ready."""
    tid = make_ticket()
    r = _add(api, tid, draft="  Refunds take 30 days.  ")
    assert r.status_code == 201 and r.json()["ticket_id"] == tid
    (row,) = _replies(tid)
    assert row["id"] == r.json()["reply_id"] and row["draft"] == "Refunds take 30 days."
    assert row["status"] == "pending" and row["reviewer"] is None
    assert db.query("SELECT status FROM tickets WHERE id=?", (tid,))[0]["status"] == "drafted"


def test_the_draft_shows_on_the_ticket_like_any_other(api, make_ticket):
    """The ticket page loads it through the normal ticket endpoint."""
    tid = make_ticket()
    _add(api, tid)
    replies = api.get(f"/api/tickets/{tid}").json()["replies"]
    assert [(x["status"], x["draft"]) for x in replies] == [("pending", "Annual plans can be refunded within 30 days.")]


def test_nothing_is_sent_and_the_ticket_is_not_resolved(api, make_ticket):
    """Adding a draft only saves it: there is no delivery and no resolution until someone approves."""
    tid = make_ticket()
    _add(api, tid)
    assert db.query("SELECT COUNT(*) AS n FROM outbox WHERE ticket_id=?", (tid,))[0]["n"] == 0
    assert db.query("SELECT status FROM tickets WHERE id=?", (tid,))[0]["status"] != "resolved"


def test_it_still_needs_a_person_to_approve_before_it_is_sent(api, make_ticket):
    """The added draft goes through the same approve endpoint as an agent draft."""
    tid = make_ticket()
    rid = _add(api, tid).json()["reply_id"]
    assert api.post(f"/api/replies/{rid}/approve", json=ME).status_code == 200
    assert db.query("SELECT status FROM replies WHERE id=?", (rid,))[0]["status"] == "sent"
    assert db.query("SELECT COUNT(*) AS n FROM outbox WHERE reply_id=?", (rid,))[0]["n"] == 1


def test_source_documents_are_stored_without_duplicates_or_unknown_ids(api, make_ticket, doc_ids):
    """Only documents that exist are recorded as the reply's sources, each once."""
    tid = make_ticket()
    _add(api, tid, source_doc_ids=[doc_ids[1], doc_ids[0], doc_ids[1], 99999999])
    assert json.loads(_replies(tid)[0]["sources"]) == [doc_ids[1], doc_ids[0]]


def test_no_sources_is_an_empty_list(api, make_ticket):
    """A draft without sources stores an empty list, not null."""
    tid = make_ticket()
    _add(api, tid)
    assert json.loads(_replies(tid)[0]["sources"]) == []


def test_an_unknown_ticket_is_404(api):
    """There is nothing to attach the draft to."""
    assert _add(api, 999999).status_code == 404


@pytest.mark.parametrize("body", [
    {"draft": "x"}, {"reviewer": "", "draft": "x"}, {"reviewer": "   ", "draft": "x"},
    {"reviewer": "me"}, {"reviewer": "me", "draft": ""}, {"reviewer": "me", "draft": "  \n "},
    {"reviewer": "me", "draft": "d" * 10001}, {"reviewer": "me", "draft": "x", "source_doc_ids": ["a"]},
    {"reviewer": "me", "draft": "x", "source_doc_ids": list(range(21))},
])
def test_invalid_requests_are_422_and_save_nothing(api, make_ticket, body):
    """A reviewer name and non-empty text are required, and the limits are enforced."""
    tid = make_ticket()
    assert api.post(f"/api/tickets/{tid}/replies", json=body).status_code == 422
    assert _replies(tid) == [] and db.query("SELECT status FROM tickets WHERE id=?", (tid,))[0]["status"] == "new"


def test_a_resolved_ticket_is_refused(api, make_ticket):
    """Replying to a closed ticket is refused with a reason that says how to proceed."""
    tid = make_ticket()
    db.execute("UPDATE tickets SET status='resolved' WHERE id=?", (tid,))
    r = _add(api, tid)
    assert r.status_code == 409 and "resolved" in r.json()["detail"] and _replies(tid) == []


def test_a_ticket_with_a_draft_waiting_is_refused(api, make_ticket):
    """Two drafts waiting at once would be confusing, so the second is refused and the first is untouched."""
    tid = make_ticket()
    first = _add(api, tid, draft="first").json()["reply_id"]
    r = _add(api, tid, draft="second")
    assert r.status_code == 409 and "waiting for approval" in r.json()["detail"]
    assert [x["id"] for x in _replies(tid)] == [first] and _replies(tid)[0]["draft"] == "first"


def test_a_rejected_draft_does_not_block_a_new_one(api, make_ticket):
    """Once the earlier draft is rejected, a new one can be added."""
    tid = make_ticket()
    first = _add(api, tid).json()["reply_id"]
    api.post(f"/api/replies/{first}/reject", json=ME)
    assert _add(api, tid, draft="better").status_code == 201


def test_the_addition_is_audited_with_who_and_which_documents(api, make_ticket, doc_ids):
    """The audit row names the reviewer, the reply and the documents, and shows in the ticket's steps."""
    tid = make_ticket()
    rid = _add(api, tid, source_doc_ids=doc_ids).json()["reply_id"]
    row = db.query("SELECT actor, detail, outcome FROM audit_log WHERE action='reply_from_docs' AND ticket_id=?", (tid,))[0]
    assert row["actor"] == "eval-reviewer" and row["detail"] == f"ticket={tid} reply={rid} docs={doc_ids[0]},{doc_ids[1]}"
    assert "needs approval" in row["outcome"]
    assert "reply_from_docs" in [s["action"] for s in api.get(f"/api/tickets/{tid}/steps").json()]
