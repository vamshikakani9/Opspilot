"""BR-24 part 2b: the AI drafts a pending reply for tickets that need a person. Mocked AI, real test database."""
import json

import pytest

from app import agent, auto_draft, config, cost_cap, db, main
from helpers import FakeClient, RaisingClient, message, own, tool_use
from llm import client as llm_client

EMAIL = "zz_autodraft@example.com"
DRAFT = message(tool_use("draft_reply", {"draft": "Hello, we are looking into the double charge.", "source_doc_ids": []}, "tu_d"))


@pytest.fixture(autouse=True)
def _switch_on():
    """Leaves the auto-draft switch at its default (on) after each test."""
    yield
    db.execute("UPDATE app_settings SET setting_value='1' WHERE setting_key='auto_draft_enabled'")


@pytest.fixture
def ticket(make_ticket):
    """Builds a triaged, analysed ticket (a billing complaint) that needs a person; extra column values can be passed."""
    def build(owner="zz_test_specialist", **cols):
        """Creates the ticket and sets `cols` on it (for example status or injection_suspected)."""
        tid = make_ticket("Charged twice", "I was charged twice for AI Pro.", EMAIL)
        base = {"status": "triaged", "category": "billing", "priority": "high", "sentiment": "negative", "injection_suspected": False,
                "auto_reply_state": "blocked"}
        base.update(cols)
        sets = ", ".join(f"{k}=?" for k in base)
        db.execute(f"UPDATE tickets SET {sets} WHERE id=?", (*base.values(), tid))
        if owner:
            own(tid, owner)
        return tid
    return build


def _row(tid):
    """Reads the auto-draft columns of a ticket."""
    return db.query("SELECT status, auto_draft_state, auto_draft_reason, auto_draft_reply_id FROM tickets WHERE id=?", (tid,))[0]


def _audits(tid, action):
    """Lists the audit rows of one action on a ticket."""
    return db.query("SELECT * FROM audit_log WHERE ticket_id=? AND action=? ORDER BY id", (tid, action))


def test_a_ticket_that_needs_a_person_gets_a_pending_draft(ticket, monkeypatch):
    """The draft is a normal pending reply, the ticket becomes drafted, and the audit row names system, model and prompts."""
    fake = FakeClient(DRAFT)
    monkeypatch.setattr(llm_client, "client", fake)
    tid = ticket()
    auto_draft.consider(tid)
    row = _row(tid)
    reply = db.query("SELECT * FROM replies WHERE ticket_id=?", (tid,))
    assert len(reply) == 1 and reply[0]["status"] == "pending" and reply[0]["id"] == row["auto_draft_reply_id"]
    assert row["status"] == "drafted" and row["auto_draft_state"] == "drafted" and row["auto_draft_reason"] is None
    assert db.query("SELECT COUNT(*) AS n FROM outbox WHERE ticket_id=?", (tid,))[0]["n"] == 0
    a = _audits(tid, "auto_draft_created")
    assert len(a) == 1 and a[0]["actor"] == "system"
    detail = json.loads(a[0]["detail"])
    assert detail["model"] == config.MODEL and "draft_system:" in detail["prompts"] and detail["reply_id"] == reply[0]["id"]


def test_the_usage_is_recorded_as_auto_draft(ticket, monkeypatch):
    """The cost counts under its own feature name, which the daily cap includes."""
    monkeypatch.setattr(llm_client, "client", FakeClient(DRAFT))
    before = db.query("SELECT ISNULL(MAX(id),0) AS m FROM api_usage")[0]["m"]
    auto_draft.consider(ticket())
    feats = {r["feature"] for r in db.query("SELECT feature FROM api_usage WHERE id>?", (before,))}
    assert feats == {"auto_draft"}
    assert "auto_draft" in open(cost_cap.__file__, encoding="utf-8").read()


def test_an_unassigned_needs_a_lead_ticket_is_still_drafted(ticket, monkeypatch):
    """Needs a lead tickets get a draft too; only the lead can approve it until someone is assigned."""
    monkeypatch.setattr(llm_client, "client", FakeClient(DRAFT))
    tid = ticket(owner=None)
    auto_draft.consider(tid)
    assert _row(tid)["auto_draft_state"] == "drafted"


def test_it_never_drafts_the_same_ticket_twice(ticket, monkeypatch):
    """A second call finds the claim taken and makes no AI call."""
    fake = FakeClient(DRAFT)
    monkeypatch.setattr(llm_client, "client", fake)
    tid = ticket()
    auto_draft.consider(tid)
    auto_draft.consider(tid)
    assert len(fake.calls) == 1
    assert db.query("SELECT COUNT(*) AS n FROM replies WHERE ticket_id=?", (tid,))[0]["n"] == 1


def test_the_claim_is_atomic():
    """Only one of two claims on the same unclaimed ticket wins."""
    from app import db as _db
    tid = _db.execute("INSERT tickets (customer_email, subject, body) VALUES (?,?,?)", (EMAIL, "EVAL claim", "x"))
    try:
        assert auto_draft._claim(tid) is True and auto_draft._claim(tid) is False
    finally:
        _db.execute("DELETE FROM tickets WHERE id=?", (tid,))


@pytest.mark.parametrize("cols,reason", [
    ({"auto_reply_state": "held"}, "No draft needed: the AI is replying"),
    ({"auto_reply_state": "sent"}, "No draft needed: the AI replied"),
    ({"status": "resolved"}, "the ticket is already resolved"),
    ({"status": "new", "category": None}, "the analysis did not finish"),
    ({"injection_suspected": True}, "the text looks like instructions to the AI"),
])
def test_skip_rules_make_no_ai_call_and_show_the_reason(ticket, monkeypatch, cols, reason):
    """Each skip case records a visible reason, an audit row, and spends nothing."""
    fake = FakeClient()
    monkeypatch.setattr(llm_client, "client", fake)
    tid = ticket(**cols)
    auto_draft.consider(tid)
    row = _row(tid)
    assert fake.calls == [] and row["auto_draft_state"] == "skipped" and row["auto_draft_reason"] == (reason if reason.startswith("No draft needed") else "No automatic draft: " + reason)
    assert len(_audits(tid, "auto_draft_skipped")) == 1
    assert db.query("SELECT COUNT(*) AS n FROM replies WHERE ticket_id=?", (tid,))[0]["n"] == 0


def test_an_existing_draft_is_not_drafted_over(ticket, monkeypatch):
    """A ticket that already holds a pending draft is skipped."""
    fake = FakeClient()
    monkeypatch.setattr(llm_client, "client", fake)
    tid = ticket()
    db.execute("INSERT replies (ticket_id, draft) VALUES (?, 'mine')", (tid,))
    auto_draft.consider(tid)
    assert fake.calls == [] and _row(tid)["auto_draft_reason"] == "No automatic draft: the ticket already has a draft"


def test_the_switch_is_on_by_default_and_off_skips(ticket, monkeypatch):
    """A fresh database has auto-draft on; switching off skips new tickets with the reason."""
    assert auto_draft.is_enabled() is True
    db.execute("UPDATE app_settings SET setting_value='0' WHERE setting_key='auto_draft_enabled'")
    fake = FakeClient()
    monkeypatch.setattr(llm_client, "client", fake)
    tid = ticket()
    auto_draft.consider(tid)
    assert fake.calls == [] and _row(tid)["auto_draft_reason"] == "No automatic draft: auto-draft is switched off"


def test_the_daily_cost_cap_skips_and_auto_draft_spend_counts(ticket, monkeypatch):
    """When today's automatic spend has reached the cap, no draft is made and the reason says so."""
    fake = FakeClient()
    monkeypatch.setattr(llm_client, "client", fake)
    monkeypatch.setattr(cost_cap, "reached", lambda: True)
    tid = ticket()
    auto_draft.consider(tid)
    assert fake.calls == [] and _row(tid)["auto_draft_reason"] == "No automatic draft: daily AI cost limit reached"
    uid = db.execute("INSERT api_usage (feature, model, input_tokens, output_tokens, total_tokens, cost_usd, latency_ms, status) "
                     "VALUES ('auto_draft', 'm', 1, 1, 2, 1.5, 1, 'ok')")
    try:
        monkeypatch.undo()
        assert cost_cap.spent_today() >= 1.5
    finally:
        db.execute("DELETE FROM api_usage WHERE id=?", (uid,))


def test_a_failure_is_audited_and_leaves_the_manual_button(ticket, monkeypatch):
    """The AI failing marks the ticket failed with a reason and never raises; the ticket stays triaged for a manual draft."""
    monkeypatch.setattr(llm_client, "client", RaisingClient(RuntimeError("boom")))
    tid = ticket()
    auto_draft.consider(tid)
    row = _row(tid)
    assert row["auto_draft_state"] == "failed" and row["status"] == "triaged" and row["auto_draft_reason"].startswith("No automatic draft:")
    a = _audits(tid, "auto_draft_failed")
    assert len(a) == 1 and a[0]["actor"] == "system" and "model" in json.loads(a[0]["detail"])
    assert db.query("SELECT COUNT(*) AS n FROM replies WHERE ticket_id=?", (tid,))[0]["n"] == 0


def test_the_agent_still_has_no_send_tool():
    """The reply agent's tools are unchanged: search, history, ticket and draft only."""
    assert {t["name"] for t in agent.AGENT_TOOLS} == {"search_docs", "get_customer_history", "get_ticket", "draft_reply"}


def test_only_the_assignee_or_lead_can_approve_an_auto_draft(ticket, monkeypatch, api, lead_api):
    """Approval rules are unchanged: another specialist gets 403, the lead can approve and send."""
    monkeypatch.setattr(llm_client, "client", FakeClient(DRAFT))
    tid = ticket(owner="zz_test_lead")
    auto_draft.consider(tid)
    rid = _row(tid)["auto_draft_reply_id"]
    assert api.post(f"/api/replies/{rid}/approve", json={}).status_code == 403
    assert lead_api.post(f"/api/replies/{rid}/approve", json={}).status_code == 200


def test_the_ticket_view_carries_the_auto_draft_fields(ticket, monkeypatch, api):
    """The ticket page can say Drafted by AI (the reply id) or why there is no draft."""
    monkeypatch.setattr(llm_client, "client", FakeClient(DRAFT))
    tid = ticket()
    auto_draft.consider(tid)
    t = api.get(f"/api/tickets/{tid}").json()
    assert t["auto_draft_state"] == "drafted" and t["auto_draft_reply_id"] == t["replies"][0]["id"]


def test_only_the_automatic_analysis_triggers_it(api, ticket, monkeypatch):
    """A manual Analyse ticket click never auto-drafts; the background analysis does, after triage."""
    triage = message(tool_use("record_triage", {"category": "billing", "priority": "high", "sentiment": "negative", "summary": "Charged twice.",
                                                 "intent": "action_request", "intent_confidence": 0.9, "is_english": True, "injection_suspected": False}))
    monkeypatch.setattr(main, "HAS_API_KEY", True)
    fake = FakeClient(triage, DRAFT)
    monkeypatch.setattr(llm_client, "client", fake)
    tid = ticket(status="new", category=None, auto_reply_state=None, owner=None)
    main._auto_triage(tid)
    assert _row(tid)["auto_draft_state"] in ("drafted", "skipped")
    fake2 = FakeClient(triage)
    monkeypatch.setattr(llm_client, "client", fake2)
    tid2 = ticket(status="new", category=None, auto_reply_state=None, owner=None)
    assert api.post(f"/api/tickets/{tid2}/triage").status_code == 200
    assert _row(tid2)["auto_draft_state"] is None


def test_the_settings_routes_are_lead_only_and_audited(api, lead_api):
    """A specialist gets 403; the lead reads, switches off and on, and each change is audited with old and new value."""
    assert api.get("/api/settings/auto-draft").status_code == 403
    assert lead_api.get("/api/settings/auto-draft").json() == {"enabled": True}
    before = db.query("SELECT ISNULL(MAX(id),0) AS m FROM audit_log")[0]["m"]
    assert lead_api.put("/api/settings/auto-draft", json={"enabled": False}).json() == {"enabled": False}
    assert lead_api.put("/api/settings/auto-draft", json={"enabled": True}).json() == {"enabled": True}
    rows = db.query("SELECT detail FROM audit_log WHERE id>? AND action='settings_changed'", (before,))
    assert [r["detail"] for r in rows] == ["auto_draft_enabled: on -> off", "auto_draft_enabled: off -> on"]
    db.execute("DELETE FROM audit_log WHERE id>?", (before,))
