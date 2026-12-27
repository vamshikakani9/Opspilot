"""The whole product flow, API to outbox, with a scripted Claude: create -> triage -> draft -> approve."""
from app import db
from helpers import FakeClient, message, own, tool_use
from llm import client as llm_client


def test_full_ticket_lifecycle(api, monkeypatch, side_effect_cleanup):
    fake = FakeClient(
        message(tool_use("record_triage", {"category": "billing", "priority": "medium", "sentiment": "neutral"})),
        message(tool_use("search_docs", {"query": "refund policy"})),
        message(tool_use("draft_reply", {"draft": "You can get a full refund within 30 days.", "source_doc_ids": [1]}, "tu_2")),
    )
    monkeypatch.setattr(llm_client, "client", fake)
    tid = None
    try:
        # 1. a customer ticket arrives
        t = api.post("/api/tickets", json={"customer_email": "life@example.com", "subject": "EVAL lifecycle",
                                           "body": "Can I get a refund?"}).json()
        tid = t["id"]
        assert t["status"] == "new"
        own(tid)   # only the assignee or the ops lead may approve

        # 2. triage
        assert api.post(f"/api/tickets/{tid}/triage").json()["category"] == "billing"
        assert api.get(f"/api/tickets/{tid}").json()["status"] == "triaged"

        # 3. agent searches the knowledge base and drafts; nothing is sent
        rid = api.post(f"/api/tickets/{tid}/draft").json()["reply_id"]
        detail = api.get(f"/api/tickets/{tid}").json()
        assert detail["status"] == "drafted" and detail["replies"][0]["status"] == "pending"
        assert db.query("SELECT COUNT(*) AS n FROM outbox WHERE ticket_id=?", (tid,))[0]["n"] == 0

        # 4. a human edits and approves: only now is it delivered
        r = api.post(f"/api/replies/{rid}/approve", json={"edited_draft": "Refund approved within 30 days."})
        assert r.json()["status"] == "sent"
        detail = api.get(f"/api/tickets/{tid}").json()
        assert detail["status"] == "resolved" and detail["replies"][0]["reviewer"] == "zz_test_specialist"
        sent = db.query("SELECT * FROM outbox WHERE ticket_id=?", (tid,))
        assert len(sent) == 1 and sent[0]["body"] == "Refund approved within 30 days." and sent[0]["to_email"] == "life@example.com"

        # 5. the audit trail tells the same story, in order
        actions = [r["action"] for r in db.query("SELECT action FROM audit_log ORDER BY id")]
        story = ["ticket_created", "triage", "tool:search_docs", "draft_reply", "tool:draft_reply", "reply_approved"]
        positions = [actions.index(a) for a in story]
        assert positions == sorted(positions)

        # 6. all three Claude calls were usage-tracked
        usage = db.query("SELECT feature FROM api_usage WHERE request_id LIKE 'msg_fake%' ORDER BY id")
        assert [u["feature"] for u in usage] == ["triage", "draft", "draft"]
    finally:
        if tid:
            db.execute("DELETE FROM outbox WHERE ticket_id=?", (tid,))
            db.execute("DELETE FROM replies WHERE ticket_id=?", (tid,))
            db.execute("DELETE FROM tickets WHERE id=?", (tid,))
