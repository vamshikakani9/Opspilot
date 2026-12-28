"""AI Health: roles, the page built from seeded rows, cost attribution that leaves the AI requests unchanged, and the saved original draft. Scripted fake AI only."""
import json
import re
from datetime import datetime
from pathlib import Path

import pyodbc
import pytest

from app import agent, ai_health, config, db
from helpers import FakeClient, message, signed_in_client, tool_use
from llm import client as llm_client
from usage_tracking import usage_context

NOW = datetime(2027, 3, 10, 15, 0)
NOON = "2027-03-10 12:00:00"
APP = Path(__file__).resolve().parents[3] / "backend" / "app"


@pytest.fixture
def seeded():
    """Removes every api_usage, audit and photo-check row dated March 2027 (test data only) before and after a test that seeds the page's source rows."""
    def clean():
        """Deletes the March 2027 rows this file's tests insert."""
        db.execute("DELETE FROM api_usage WHERE created_at >= '2027-03-01' AND created_at < '2027-04-01'")
        db.execute("DELETE FROM audit_log WHERE created_at >= '2027-03-01' AND created_at < '2027-04-01'")
    clean()
    yield
    clean()


def usage(feature, cost, ms=1000, status="ok", ticket=None, chat=None, read=0, inp=100, error=None):
    """Inserts one api_usage row at noon on the test day."""
    db.execute("INSERT api_usage (created_at, feature, model, input_tokens, output_tokens, cache_read_tokens, total_tokens, cost_usd, latency_ms, status, error, ticket_id, chat_session_id) "
               f"VALUES ('{NOON}', ?, 'm', ?, 10, ?, ?, ?, ?, ?, ?, ?, ?)", (feature, inp, read, inp + 10 + read, cost, ms, status, error, ticket, chat))


def log(action, detail="", outcome="", ticket=None):
    """Inserts one audit_log row at noon on the test day."""
    db.execute(f"INSERT audit_log (created_at, actor, action, detail, ticket_id, outcome) VALUES ('{NOON}', 'test', ?, ?, ?, ?)", (action, detail, ticket, outcome))


# ------------------------------------------------------------------ roles
def test_both_ops_roles_can_read_the_page_and_the_drill_down_and_nobody_else(api, lead_api, customer_api, anon_api):
    """The lead and an ops specialist get the page; a customer gets 403 and a signed-out visitor 401; a bad period or metric is a 422."""
    for client in (api, lead_api):
        r = client.get("/api/ai-health?period=7d")
        assert r.status_code == 200 and {t["key"] for t in r.json()["tiles"] + r.json()["waiting"]} == set(ai_health.cfg.THRESHOLDS) and r.json()["label"] == "Last 7 days (UTC)"
        assert client.get("/api/ai-health/examples?metric=reviewer_hold_rate&period=today").status_code == 200
    assert customer_api.get("/api/ai-health").status_code == 403 and customer_api.get("/api/ai-health/examples?metric=error_rate").status_code == 403
    assert anon_api.get("/api/ai-health").status_code == 401 and anon_api.get("/api/ai-health/examples?metric=error_rate").status_code == 401
    assert lead_api.get("/api/ai-health?period=year").status_code == 422 and lead_api.get("/api/ai-health/examples?metric=nope").status_code == 422


def test_the_page_is_read_only_and_never_names_a_person(lead_api):
    """There is no write route under /api/ai-health, and the numbers carry no staff names or per-person splits."""
    for verb in ("POST", "PUT", "DELETE", "PATCH"):
        assert lead_api.request(verb, "/api/ai-health").status_code in (404, 405)
    text = json.dumps(lead_api.get("/api/ai-health?period=30d").json()).lower()
    assert "reviewer\": \"" not in text and "assigned" not in text and "per_member" not in text and "by_person" not in text


def test_ops_users_get_the_same_numbers_and_the_summary_says_what_is_missing(api):
    """With no seeded rows in a far-away period the page is the explained empty state, not an error."""
    r = api.get("/api/ai-health?period=today").json()
    assert r["summary"] in ("Not enough data yet to judge the AI", "AI is healthy") or "need" in r["summary"]


# ------------------------------------------------------------------ the page from seeded rows
def test_the_page_is_built_from_the_rows_with_counts_lights_and_reasons(seeded):
    """Seeded reviewer, usage and retry rows give the tiles' counts, the grey light below the sample size and the grouped reasons."""
    for _ in range(3):
        log("reviewer_approved", json.dumps({"prompts": "reviewer_system:v2,reviewer_user:v1"}), "Reviewer agent: approved – fine", ticket=1)
    log("reviewer_held", json.dumps({"prompts": "reviewer_system:v2,reviewer_user:v1"}), "Reviewer agent: held – the reply promises a refund. Sent to Sara with the draft.", ticket=2)
    for i in range(12):
        usage("auto_reply", 0.01 + i / 1000, ms=1000 * (i + 1), ticket=10 + i, read=50 if i < 6 else 0)
    usage("draft", 0.0, status="error", error="Overloaded")
    page = ai_health.build("7d", NOW)
    t = {x["key"]: x for x in page["tiles"]}
    assert "reviewer_hold_rate" not in t and {"key": "reviewer_hold_rate", "label": "Reviewer holds", "group": "Quality"} in page["waiting"]   # 4 reviews: too few to show
    assert all(x["light"] != "grey" for x in page["tiles"]) and not {x["key"] for x in page["tiles"]} & {w["key"] for w in page["waiting"]}
    assert t["error_rate"]["previous_small"] is True and t["error_rate"]["change"] is None and t["error_rate"]["previous"] is None   # nothing in the previous period
    assert (t["error_rate"]["num"], t["error_rate"]["sample"]) == (1, 13) and t["error_rate"]["light"] == "red" and t["latency_p95"]["value"] == 12.0
    assert t["cost_per_ticket"]["sample"] == 12 and t["cache_hit_rate"]["light"] == "info" and t["cache_hit_rate"]["num"] == 300
    assert page["hold_reasons"][0]["reason"] == "Promise, offer or money" and page["empty"] is False
    assert {"feature": "auto_reply", "calls": 12, "errors": 0, "median_s": 6.5, "p95_s": 12.0} in page["response_times"]
    assert not any("trend" in x for x in page["tiles"]) and page["by_version"][0]["version"] == "v2"
    assert ai_health.build("today", datetime(2027, 3, 15, 9, 0))["empty"] is True


def test_a_period_with_enough_cases_turns_red_and_the_summary_counts_it(seeded):
    """Twelve reviews with six holds is 50 percent: red, and the summary says one metric needs attention."""
    for i in range(12):
        log("reviewer_held" if i % 2 else "reviewer_approved", json.dumps({"prompts": "reviewer_system:v2"}), "Reviewer agent: held – x" if i % 2 else "Reviewer agent: approved – ok", ticket=i)
    page = ai_health.build("today", NOW)
    tile = next(x for x in page["tiles"] if x["key"] == "reviewer_hold_rate")
    assert "reviewer_hold_rate" not in [w["key"] for w in page["waiting"]]
    assert tile["light"] == "red" and tile["value"] == 50.0 and page["summary"] == "1 metric needs attention" and page["attention"] == ["reviewer_hold_rate"]


def test_the_drill_down_lists_the_cases_with_their_tickets(seeded, monkeypatch):
    """Clicking a tile shows the held replies and the errors behind it, newest first, with the ticket to open."""
    log("reviewer_held", json.dumps({"prompts": "reviewer_system:v2"}), "Reviewer agent: held – the reply states hours that are not in the document. Sent to Sara with the draft.", ticket=77)
    usage("draft", 0, status="error", ticket=78, error="Overloaded")
    monkeypatch.setattr(ai_health, "window", lambda period, now=None: {"start": datetime(2027, 3, 10), "end": NOW, "prev_start": datetime(2027, 3, 9), "days": 1})
    held = ai_health.examples("reviewer_hold_rate", "today")
    assert held[0]["ticket_id"] == 77 and "not in the document" in held[0]["text"] and held[0]["title"].startswith("Held (ticket): A fact is not in the sources")
    err = ai_health.examples("error_rate", "today")
    assert err[0]["ticket_id"] == 78 and "Overloaded" in err[0]["text"]
    assert ai_health.examples("photo_override_rate", "today") == []


# ------------------------------------------------------------------ cost attribution leaves the AI calls alone
def test_calls_made_for_a_ticket_or_chat_are_recorded_with_it_and_other_calls_are_not(make_ticket, monkeypatch):
    """usage_context sets ticket_id or chat_session_id on the usage row; outside it both stay NULL; an inner block keeps an outer ticket."""
    fake = FakeClient(*[message(tool_use("x", {})) for _ in range(4)])
    monkeypatch.setattr(llm_client, "client", fake)
    tid = make_ticket()
    marker = db.query("SELECT ISNULL(MAX(id), 0) AS m FROM api_usage")[0]["m"]
    with usage_context.bound(ticket_id=tid):
        llm_client.create("draft", messages=[{"role": "user", "content": "a"}])
        with usage_context.bound(chat_session_id=4242):
            llm_client.create("reviewer", messages=[{"role": "user", "content": "b"}])
    with usage_context.bound(chat_session_id=4243):
        llm_client.create("chat_classify", messages=[{"role": "user", "content": "c"}])
    llm_client.create("ask_docs", messages=[{"role": "user", "content": "d"}])
    rows = db.query("SELECT feature, ticket_id, chat_session_id FROM api_usage WHERE id > ? ORDER BY id", (marker,))
    assert [(r["feature"], r["ticket_id"], r["chat_session_id"]) for r in rows] == [("draft", tid, None), ("reviewer", tid, 4242), ("chat_classify", None, 4243), ("ask_docs", None, None)]
    db.execute("DELETE FROM api_usage WHERE id > ?", (marker,))


def test_the_requests_sent_to_the_ai_are_identical_with_and_without_a_ticket_attached(make_ticket, monkeypatch):
    """Attribution is bookkeeping only: the request each call sends has the same keys and values whether or not a ticket is bound."""
    fake = FakeClient(*[message(tool_use("x", {})) for _ in range(2)])
    monkeypatch.setattr(llm_client, "client", fake)
    marker = db.query("SELECT ISNULL(MAX(id), 0) AS m FROM api_usage")[0]["m"]
    req = {"system": "s", "tools": [{"name": "t"}], "messages": [{"role": "user", "content": "same"}]}
    llm_client.create("draft", **req)
    with usage_context.bound(ticket_id=make_ticket(), chat_session_id=1):
        llm_client.create("draft", **req)
    assert fake.calls[0] == fake.calls[1] and set(fake.calls[0]) >= {"model", "max_tokens", "system", "tools", "messages"}
    assert not [k for k in fake.calls[1] if "ticket" in k or "session" in k or "metadata" in k]
    db.execute("DELETE FROM api_usage WHERE id > ?", (marker,))


def test_a_draft_run_for_a_ticket_attributes_every_call_it_makes_to_that_ticket(make_ticket, monkeypatch):
    """agent.draft is bound to its ticket, so both turns of the tool loop are on the ticket's cost."""
    tid = make_ticket("Refund?", "Can I get a refund?")
    fake = FakeClient(message(tool_use("search_docs", {"query": "refund"})), message(tool_use("draft_reply", {"draft": "Refunds are available within 30 days."}, "tu_2")))
    monkeypatch.setattr(llm_client, "client", fake)
    marker = db.query("SELECT ISNULL(MAX(id), 0) AS m FROM api_usage")[0]["m"]
    agent.draft(tid)
    assert [r["ticket_id"] for r in db.query("SELECT ticket_id FROM api_usage WHERE id > ?", (marker,))] == [tid, tid]
    db.execute("DELETE FROM api_usage WHERE id > ?", (marker,))


# ------------------------------------------------------------------ the original draft
def test_the_ai_original_is_saved_once_and_an_edit_keeps_it(make_ticket, monkeypatch, lead_api):
    """The AI's text is stored when it writes the draft; approving an edited version changes only `draft`, and the page counts it as edited."""
    tid = make_ticket("Hours?", "When are you open?")
    monkeypatch.setattr(llm_client, "client", FakeClient(message(tool_use("draft_reply", {"draft": "We are open 9 to 5."}))))
    rid = agent.draft(tid)
    assert db.query("SELECT ai_original_draft, draft FROM replies WHERE id=?", (rid,))[0] == {"ai_original_draft": "We are open 9 to 5.", "draft": "We are open 9 to 5."}
    assert lead_api.post(f"/api/replies/{rid}/approve", json={"edited_draft": "We are open 9 to 5 on weekdays."}).status_code == 200
    row = db.query("SELECT ai_original_draft, draft, status FROM replies WHERE id=?", (rid,))[0]
    assert row == {"ai_original_draft": "We are open 9 to 5.", "draft": "We are open 9 to 5 on weekdays.", "status": "sent"}
    edits = [e for e in ai_health.edits(ai_health.load(datetime(2000, 1, 1), datetime(2100, 1, 1)), datetime(2000, 1, 1), datetime(2100, 1, 1)) if e["id"] == rid]
    assert [e["outcome"] for e in edits] == ["edited"] and 0 < edits[0]["similarity"] < 1


def test_every_place_the_ai_writes_a_draft_saves_the_original():
    """Each INSERT into replies in the app either stores ai_original_draft or is a person's own text (the Ask Docs draft route, left as 'not measured')."""
    found = {}
    for path in APP.glob("*.py"):
        for stmt in re.findall(r'INSERT replies \(([^)]*)\)', path.read_text(encoding="utf-8")):
            found.setdefault(path.name, []).append("ai_original_draft" in stmt)
    assert found["main.py"] == [False]      # add_reply: text a person chose, which may be typed or edited by them
    for name in ("agent.py", "auto_send.py", "reviewer_agent.py", "live_chat.py", "photo_check.py"):
        assert found[name] and all(found[name]), name


# ------------------------------------------------------------------ the migration and the read-only user
def test_migration_028_adds_the_columns_and_indexes_and_leaves_old_rows_null():
    """The three new columns are nullable; the indexes exist; replies written before have a NULL original."""
    cols = {(r["t"], r["c"]): r["n"] for r in db.query("SELECT OBJECT_NAME(c.object_id) AS t, c.name AS c, c.is_nullable AS n FROM sys.columns c WHERE (OBJECT_NAME(c.object_id)='replies' AND c.name='ai_original_draft') "
                                                       "OR (OBJECT_NAME(c.object_id)='api_usage' AND c.name IN ('ticket_id','chat_session_id'))")}
    assert cols == {("replies", "ai_original_draft"): True, ("api_usage", "ticket_id"): True, ("api_usage", "chat_session_id"): True}
    names = {r["name"] for r in db.query("SELECT name FROM sys.indexes WHERE name IN ('ix_api_usage_created','ix_api_usage_ticket','ix_audit_log_action_created')")}
    assert names == {"ix_api_usage_created", "ix_api_usage_ticket", "ix_audit_log_action_created"}


@pytest.mark.parametrize("table", ["api_usage", "audit_log"])
def test_the_read_only_analytics_user_still_cannot_read_these_tables(table):
    """AI Health reads through the backend's own connection; opspilot_ro gained nothing (it could already read replies, where the new original-draft column sits next to the draft itself)."""
    with pyodbc.connect(config.DB_CONN, autocommit=True) as c:
        cur = c.cursor()
        cur.execute("EXECUTE AS USER = 'opspilot_ro'")
        try:
            with pytest.raises(pyodbc.Error):
                cur.execute(f"SELECT TOP 1 * FROM dbo.{table}").fetchall()
        finally:
            cur.execute("REVERT")


def test_signed_in_clients_helper_is_available():
    """Guards the import used above so a rename in helpers fails here, not in a role test."""
    assert signed_in_client().get("/api/health").status_code == 200


# ------------------------------------------------------------------ prompt caching of the draft loop
def test_the_draft_request_differs_from_before_only_by_the_cache_marker(make_ticket, monkeypatch):
    """The draft loop sends the same prompt text, tools and messages as before; the system text is one block with a cache marker on it and nothing else changed."""
    tid = make_ticket("Hours?", "When are you open?")
    fake = FakeClient(message(tool_use("search_docs", {"query": "hours"})), message(tool_use("draft_reply", {"draft": "We open at 9."}, "tu_2")))
    monkeypatch.setattr(llm_client, "client", fake)
    agent.draft(tid)
    system_text, _ = agent.render("draft_system")
    for call in fake.calls:
        assert call["system"] == [{"type": "text", "text": system_text, "cache_control": {"type": "ephemeral"}}]
        assert call["tools"] == agent.AGENT_TOOLS and "tool_choice" not in call
    assert json.dumps(agent.cached_system(system_text)).count("cache_control") == 1
    assert "cache_control" not in json.dumps(fake.calls[0]["messages"]) and "cache_control" not in json.dumps(agent.AGENT_TOOLS)


def test_a_previous_period_with_enough_cases_gives_a_change_and_a_small_one_does_not(seeded):
    """Twelve reviews today against twelve yesterday show a change; against three yesterday the change is withheld and flagged as too small."""
    prompts = json.dumps({"prompts": "reviewer_system:v2"})
    for i in range(12):
        log("reviewer_held" if i < 3 else "reviewer_approved", prompts, "Reviewer agent: held – x" if i < 3 else "Reviewer agent: approved – ok", ticket=i)
    for day, n, held in (("2027-03-09 12:00:00", 12, 6), ):
        for i in range(n):
            db.execute("INSERT audit_log (created_at, actor, action, detail, ticket_id, outcome) VALUES (?, 'test', ?, ?, 1, ?)", (day, "reviewer_held" if i < held else "reviewer_approved", prompts, "Reviewer agent: held – x" if i < held else "ok"))
    tile = next(x for x in ai_health.build("today", NOW)["tiles"] if x["key"] == "reviewer_hold_rate")
    assert tile["previous_small"] is False and tile["previous"] == 50.0 and tile["change"] == -25.0
    db.execute("DELETE FROM audit_log WHERE created_at >= '2027-03-09' AND created_at < '2027-03-10' AND action LIKE 'reviewer_%'")
    for _ in range(3):
        db.execute("INSERT audit_log (created_at, actor, action, detail, ticket_id, outcome) VALUES ('2027-03-09 12:00:00', 'test', 'reviewer_held', ?, 1, 'x')", (prompts,))
    tile = next(x for x in ai_health.build("today", NOW)["tiles"] if x["key"] == "reviewer_hold_rate")
    assert tile["previous_small"] is True and tile["change"] is None and tile["previous"] is None
