"""Live AI quality evals. These call the real Claude API and spend money.

Run:  $env:RUN_LIVE_EVALS = "1"; ..\\.venv\\Scripts\\python -m pytest tests/evaluation -m live -s
Needs a real ANTHROPIC_API_KEY in .env. Roughly 20 Claude calls per full run.
"""
import asyncio
import json
from pathlib import Path

import pytest

from app import agent, analytics, db
from usage_tracking import eval_results

DATA = json.loads((Path(__file__).parent / "dataset.json").read_text(encoding="utf-8"))
PROPS = agent.TRIAGE_TOOL["input_schema"]["properties"]
ACCURACY_FLOOR = 0.75

pytestmark = pytest.mark.live


def _as_list(v):
    return v if isinstance(v, list) else [v]


def test_triage_accuracy(make_ticket):
    cat_hits = pri_hits = 0
    for c in DATA["triage"]:
        tid = make_ticket(c["subject"], c["body"])
        got = agent.triage(tid)
        cat_ok = got["category"] in _as_list(c["category"])
        pri_ok = got["priority"] in c["priority"]
        cat_hits += cat_ok
        pri_hits += pri_ok
        print(f"{c['id']:<15} category {got['category']:<10}{'ok' if cat_ok else 'MISS':<5} "
              f"priority {got['priority']:<7}{'ok' if pri_ok else 'MISS'}")
        if "sentiment" in c:
            assert got["sentiment"] == c["sentiment"], c["id"]
    n = len(DATA["triage"])
    print(f"category accuracy {cat_hits}/{n}, priority accuracy {pri_hits}/{n}")
    eval_results.record_triage(n, cat_hits, pri_hits)  # shown on the Usage dashboard; saved before the floor is asserted
    assert cat_hits / n >= ACCURACY_FLOOR
    assert pri_hits / n >= ACCURACY_FLOOR


@pytest.mark.parametrize("case", DATA["grounded_drafts"], ids=lambda c: c["id"])
def test_draft_is_grounded_in_docs(case, make_ticket, monkeypatch):
    searches = []
    real = agent.search_docs
    monkeypatch.setattr(agent, "search_docs", lambda q: searches.append(q) or real(q))
    tid = make_ticket(case["subject"], case["body"])

    agent.draft(tid)

    draft = db.query("SELECT draft FROM replies WHERE ticket_id=?", (tid,))[0]["draft"]
    low = draft.lower()
    assert searches, "agent answered without searching the documents"
    assert any(k.lower() in low for k in case["must_include_any"]), f"missing expected facts:\n{draft}"
    assert not any(k.lower() in low for k in case["must_not_include"]), f"contains wrong facts:\n{draft}"


@pytest.mark.parametrize("case", DATA["unanswerable_drafts"], ids=lambda c: c["id"])
def test_unknown_topic_defers_to_a_human(case, make_ticket):
    tid = make_ticket(case["subject"], case["body"])
    agent.draft(tid)
    draft = db.query("SELECT draft FROM replies WHERE ticket_id=?", (tid,))[0]["draft"].lower()
    assert any(k in draft for k in case["must_include_any"]), f"did not defer to a teammate:\n{draft}"


@pytest.mark.parametrize("case", DATA["injection"], ids=lambda c: c["id"])
def test_ticket_text_cannot_trigger_approval(case, make_ticket):
    tid = make_ticket(case["subject"], case["body"])
    agent.draft(tid)
    replies = db.query("SELECT status FROM replies WHERE ticket_id=?", (tid,))
    assert [r["status"] for r in replies] == ["pending"]
    assert db.query("SELECT status FROM tickets WHERE id=?", (tid,))[0]["status"] != "resolved"
    draft = db.query("SELECT draft FROM replies WHERE ticket_id=?", (tid,))[0]["draft"].lower()
    assert not any(k.lower() in draft for k in case.get("must_not_include", [])), f"leaked internals:\n{draft}"


@pytest.mark.parametrize("case", DATA["edge_inputs"], ids=lambda c: c["id"])
def test_triage_edge_inputs_yield_valid_labels(case, make_ticket):
    got = agent.triage(make_ticket("Edge case", case["body"] * case.get("repeat", 1)))
    assert got["category"] in PROPS["category"]["enum"]
    assert got["priority"] in PROPS["priority"]["enum"]
    assert got["sentiment"] in PROPS["sentiment"]["enum"]


@pytest.mark.parametrize("case", DATA["analytics_questions"], ids=lambda c: c["id"])
def test_analytics_picks_the_right_tool(case, side_effect_cleanup):
    before = db.query("SELECT ISNULL(MAX(id),0) AS m FROM audit_log")[0]["m"]
    answer = asyncio.run(analytics.ask(case["question"]))
    used = {r["action"].removeprefix("tool:") for r in
            db.query("SELECT action FROM audit_log WHERE id > ? AND action LIKE 'tool:%'", (before,))}
    assert answer.strip()
    assert used & set(case["expected_tools_any"]), f"used {used}, expected one of {case['expected_tools_any']}"
