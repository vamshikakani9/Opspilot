"""Live intent eval: the 32 labelled tickets in intent_dataset.json against real Claude. Spends money (32 triage calls);
never run without the owner's say-so.

Run:  $env:RUN_LIVE_EVALS = "1"; ..\\.venv\\Scripts\\python -m pytest tests/evaluation/test_live_intent.py -m live -s
Reports precision and recall for informational, precision by confidence bucket and which tickets would be auto-replied
wrongly. The floor is on precision only, never on recall: a missed answer costs little, a wrong automatic send costs a lot.
"""
import intent_eval
import pytest

from app import agent, db

pytestmark = pytest.mark.live
PRECISION_FLOOR = 0.9


def test_intent_precision_and_what_would_be_auto_replied(make_ticket):
    """Informational precision meets the floor, and no needs_action ticket would pass every intent check and the topic list."""
    rows = []
    for c in intent_eval.CASES:
        tid = make_ticket(c["subject"], c["body"], "zz_intent_eval@example.com")
        got = agent.triage(tid)
        rows.append((c, got))
        print(f"{c['id']:<4} want {c['label']:<13} got {got['intent']:<13} {got['intent_confidence']:.2f} english={got['is_english']} injection={got['injection_suspected']}")
        db.execute("UPDATE tickets SET similar_ticket_id=NULL WHERE id=?", (tid,))
    result = intent_eval.score(rows)
    print(result)
    print("informational tickets the topic list wrongly blocks:", intent_eval.wrongly_blocked())
    assert result["precision"] is None or result["precision"] >= PRECISION_FLOOR
    assert not result["wrong_auto_replies"], result["wrong_auto_replies"]
