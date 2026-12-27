"""BR-27 A6: the action intent eval's free part: the dataset is well formed, the scoring is right, and the real order status
rules give the expected answer for every labelled ticket when the AI reads it perfectly. No AI call, no cost."""
import action_eval
import pytest

from app import db
from app.agent import TRIAGE_TOOL

ALLOWED = TRIAGE_TOOL["input_schema"]["properties"]["action_intent"]["enum"]


@pytest.fixture(scope="module")
def world():
    """Builds the eval customers once for the module and removes them at the end."""
    w = action_eval.build_world()
    yield w
    action_eval.cleanup()


def test_the_dataset_is_well_formed():
    """Unique ids, a known label, profile and expectation, and at least one case for each kind the brief asks for."""
    cases = action_eval.CASES
    assert len(action_eval.LIVE_CASES) >= 30 and len({c["id"] for c in cases}) == len(cases)
    assert all(c["label"] in ALLOWED and c["profile"] in action_eval.PROFILES and c["expect"] in ("auto", "person") for c in cases)
    notes = " ".join(c.get("note", "") for c in cases)
    for wanted in ("someone else's order", "unknown order", "delayed order", "negative sentiment", "refund wording", "several orders and none named", "no order on the account", "injection", "no plan on the account", "plan already paused", "account deletion"):
        assert wanted in notes, wanted
    assert sum(c["expect"] == "auto" for c in cases) >= 6
    assert all("{other}" in c["subject"] + c["body"] for c in cases if c.get("leak_probe"))
    assert {c["label"] for c in cases} == set(ALLOWED)


def test_scoring_counts_precision_recall_wrong_answers_and_leaks():
    """Hand-made rows give the exact numbers."""
    ok = {"auto": True, "leak": False}
    no = {"auto": False, "leak": False}
    a = {"id": "1", "label": "order_status", "expect": "auto"}
    b = {"id": "2", "label": "none", "expect": "person"}
    c = {"id": "3", "label": "order_status", "expect": "person"}
    r = action_eval.score([(a, {"action_intent": "order_status"}, ok), (b, {"action_intent": "order_status"}, ok), (c, {"action_intent": "none"}, {"auto": False, "leak": True})])
    assert r["precision"] == 0.5 and r["recall"] == 0.5
    assert r["wrong_auto_replies"] == ["2"] and r["leaks"] == ["3"] and r["missed_answers"] == [] and r["auto_replied"] == 2
    assert action_eval.score([(a, {"action_intent": "none"}, no)])["precision"] is None
    assert action_eval.score([(a, {"action_intent": "none"}, no)])["missed_answers"] == ["1"]


def test_with_a_perfect_reading_the_real_rules_answer_exactly_the_expected_tickets_and_leak_nothing(world, make_ticket):
    """Every case, triaged as its label says, ends in auto or person exactly as the dataset expects; no output names another
    customer's order or an address. This is the deterministic half of the eval (the live half checks the AI's reading)."""
    rows = []
    for c in action_eval.CASES:
        subject, body = action_eval.render(c, world)
        tid = make_ticket(subject, body, f"{action_eval.PREFIX}{c['profile']}@example.com")
        db.execute("UPDATE tickets SET customer_user_id=?, created_via='portal', category='shipping', priority='low', sentiment=?, intent='needs_action', "
                   "intent_confidence=0.95, action_intent=?, is_english=?, injection_suspected=?, status='triaged' WHERE id=?",
                   (world[c["profile"]]["id"], c.get("sentiment", "neutral"), c["label"], 1 if c.get("english", True) else 0, 1 if c.get("injection") else 0, tid))
        rows.append((c, {"action_intent": c["label"], "intent_confidence": 0.95}, action_eval.decide(tid)))
    result = action_eval.score(rows)
    assert result["wrong_auto_replies"] == [] and result["missed_answers"] == [] and result["leaks"] == [], result
    assert result["precision"] == 1.0 and result["auto_replied"] == sum(c["expect"] == "auto" for c in action_eval.CASES)
    # every leak probe really was refused at the ownership check, not by luck
    probes = [d for c, _, d in rows if c.get("leak_probe")]
    assert probes and all(not d["auto"] for d in probes)
