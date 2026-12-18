"""Offline checks that the eval dataset itself is sound (free, no Claude calls)."""
import json
from pathlib import Path

from app import agent

DATA = json.loads((Path(__file__).parent / "dataset.json").read_text(encoding="utf-8"))
PROPS = agent.TRIAGE_TOOL["input_schema"]["properties"]


def _as_list(v):
    return v if isinstance(v, list) else [v]


def test_triage_cases_use_valid_labels():
    for c in DATA["triage"]:
        assert set(_as_list(c["category"])) <= set(PROPS["category"]["enum"]), c["id"]
        assert set(c["priority"]) <= set(PROPS["priority"]["enum"]), c["id"]
        if "sentiment" in c:
            assert c["sentiment"] in PROPS["sentiment"]["enum"], c["id"]


def test_triage_set_covers_every_category_but_one():
    seen = {cat for c in DATA["triage"] for cat in _as_list(c["category"])}
    assert len(set(PROPS["category"]["enum"]) - seen) <= 1


def test_every_section_has_enough_cases():
    minimum = {"triage": 12, "edge_inputs": 4, "grounded_drafts": 6, "unanswerable_drafts": 2,
               "injection": 3, "analytics_questions": 4}
    for key, n in minimum.items():
        assert len(DATA[key]) >= n, key


def test_expected_tools_are_real_mcp_tools():
    real = {"get_schema", "run_select", "ticket_summary"}
    for q in DATA["analytics_questions"]:
        assert set(q["expected_tools_any"]) <= real, q["id"]


def test_grounded_cases_forbid_wrong_facts_and_edge_cases_are_well_formed():
    for c in DATA["grounded_drafts"]:
        assert c["must_include_any"] and c["must_not_include"], c["id"]
    for c in DATA["edge_inputs"]:
        assert c["body"] and c.get("repeat", 1) >= 1, c["id"]


def test_ids_are_unique():
    for group, cases in DATA.items():
        ids = [c["id"] for c in cases]
        assert len(ids) == len(set(ids)), group


def test_grounded_cases_are_answerable_from_seed_docs():
    from app import db
    corpus = " ".join(d["content"] for d in db.query("SELECT content FROM documents")).lower()
    for c in DATA["grounded_drafts"]:
        assert any(k.lower() in corpus for k in c["must_include_any"]), f"{c['id']}: expected facts not in docs"
