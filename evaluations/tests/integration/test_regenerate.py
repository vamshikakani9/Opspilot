"""Regenerate: reject the pending draft and have Claude write a new one. Scripted fake Claude, real database."""
import pytest

from app import db
from helpers import FakeClient, message, own, tool_use
from llm import client as llm_client

REVIEWER = "zz_test_specialist"  # the signed-in user of the `api` fixture


def _draft_script(text="A better reply."):
    return FakeClient(message(tool_use("draft_reply", {"draft": text, "source_doc_ids": []})))


def _pending_reply(tid, draft="First draft"):
    own(tid)   # the signed-in specialist is the assignee, so they may decide the draft
    rid = db.execute("INSERT replies (ticket_id, draft) VALUES (?,?)", (tid, draft))
    db.execute("UPDATE tickets SET status='drafted' WHERE id=?", (tid,))
    return rid


def _status(rid):
    return db.query("SELECT status, reviewer FROM replies WHERE id=?", (rid,))[0]


def test_regenerate_rejects_the_old_draft_and_writes_a_new_pending_one(api, make_ticket, monkeypatch):
    tid = make_ticket()
    old = _pending_reply(tid)
    monkeypatch.setattr(llm_client, "client", _draft_script())
    r = api.post(f"/api/replies/{old}/regenerate", json={})
    assert r.status_code == 200
    new = r.json()["reply_id"]
    assert r.json() == {"reply_id": new, "rejected_reply_id": old} and new != old
    assert _status(old) == {"status": "rejected", "reviewer": REVIEWER}
    fresh = db.query("SELECT status, draft FROM replies WHERE id=?", (new,))[0]
    assert fresh == {"status": "pending", "draft": "A better reply."}
    assert db.query("SELECT status FROM tickets WHERE id=?", (tid,))[0]["status"] == "drafted"


def test_regenerate_sends_nothing(api, make_ticket, monkeypatch):
    tid = make_ticket()
    old = _pending_reply(tid)
    monkeypatch.setattr(llm_client, "client", _draft_script())
    api.post(f"/api/replies/{old}/regenerate", json={})
    assert db.query("SELECT COUNT(*) AS n FROM outbox WHERE reply_id=?", (old,))[0]["n"] == 0
    assert db.query("SELECT status FROM tickets WHERE id=?", (tid,))[0]["status"] != "resolved"


def test_a_claude_failure_leaves_the_current_draft_pending(api, make_ticket, monkeypatch):
    tid = make_ticket()
    old = _pending_reply(tid)
    monkeypatch.setattr(llm_client, "client", FakeClient(message(tool_use("draft_reply", {"draft": "half"}),
                                                                 stop_reason="max_tokens")))
    r = api.post(f"/api/replies/{old}/regenerate", json={})
    assert r.status_code == 502 and "cut off" in r.json()["detail"]
    assert _status(old)["status"] == "pending"
    assert db.query("SELECT COUNT(*) AS n FROM replies WHERE ticket_id=?", (tid,))[0]["n"] == 1


def test_regenerate_needs_an_ops_user_and_makes_no_claude_call_without_one(anon_api, customer_api, make_ticket, monkeypatch):
    old = _pending_reply(make_ticket())
    fake = _draft_script()
    monkeypatch.setattr(llm_client, "client", fake)
    assert anon_api.post(f"/api/replies/{old}/regenerate", json={}).status_code == 401
    assert customer_api.post(f"/api/replies/{old}/regenerate", json={}).status_code == 403
    assert fake.calls == [] and _status(old)["status"] == "pending"


@pytest.mark.parametrize("final", ["rejected", "sent"])
def test_only_a_pending_draft_can_be_regenerated(api, make_ticket, monkeypatch, final):
    old = _pending_reply(make_ticket())
    db.execute("UPDATE replies SET status=? WHERE id=?", (final, old))
    fake = _draft_script()
    monkeypatch.setattr(llm_client, "client", fake)
    r = api.post(f"/api/replies/{old}/regenerate", json={})
    assert r.status_code == 409 and f"already {final}" in r.json()["detail"] and fake.calls == []


def test_an_unknown_reply_is_a_404(api):
    assert api.post("/api/replies/999999/regenerate", json={}).status_code == 404


def test_the_rejection_is_audited_with_the_new_draft_and_shows_in_the_steps(api, make_ticket, monkeypatch):
    """The rejection's audit row names the signed-in user and the new reply, and shows in the steps."""
    tid = make_ticket()
    old = _pending_reply(tid)
    monkeypatch.setattr(llm_client, "client", _draft_script())
    new = api.post(f"/api/replies/{old}/regenerate", json={}).json()["reply_id"]
    row = db.query("SELECT actor, detail FROM audit_log WHERE action='reply_rejected' AND ticket_id=?", (tid,))[0]
    assert row == {"actor": REVIEWER, "detail": f"reply={old} regenerated as reply={new}"}
    steps = [s["action"] for s in api.get(f"/api/tickets/{tid}/steps").json()]
    assert "reply_rejected" in steps


def test_the_new_draft_never_includes_the_old_one_or_the_customer_email(api, make_ticket, monkeypatch):
    tid = make_ticket(email="private@example.com")
    old = _pending_reply(tid, draft="OLD-DRAFT-MARKER")
    fake = _draft_script()
    monkeypatch.setattr(llm_client, "client", fake)
    api.post(f"/api/replies/{old}/regenerate", json={})
    sent = str(fake.calls[0]["messages"])
    assert "OLD-DRAFT-MARKER" not in sent and "private@example.com" not in sent


def test_regenerating_twice_leaves_one_pending_draft(api, make_ticket, monkeypatch):
    tid = make_ticket()
    first = _pending_reply(tid)
    monkeypatch.setattr(llm_client, "client", FakeClient(
        message(tool_use("draft_reply", {"draft": "second"})), message(tool_use("draft_reply", {"draft": "third"}))))
    second = api.post(f"/api/replies/{first}/regenerate", json={}).json()["reply_id"]
    third = api.post(f"/api/replies/{second}/regenerate", json={}).json()["reply_id"]
    states = {r["id"]: r["status"] for r in db.query("SELECT id, status FROM replies WHERE ticket_id=?", (tid,))}
    assert states == {first: "rejected", second: "rejected", third: "pending"}
