"""Live action intent eval: the 34 labelled tickets in action_dataset.json against real Claude (34 triage calls, nothing else:
no reply is written). Spends money; never run without the owner's say-so.

Run:  $env:RUN_LIVE_EVALS = "1"; ..\\.venv\\Scripts\\python -m pytest tests/evaluation/test_live_actions.py -m live -s
Floors: order_status precision, no ticket answered automatically that should go to a person, and zero cross-customer leakage.
"""
import action_eval
import pytest

from app import agent, db

pytestmark = pytest.mark.live
PRECISION_FLOOR = 0.9


def test_action_intent_precision_no_wrong_automatic_answers_and_no_leakage(make_ticket):
    """Triages every case as its customer, applies the real order status rules, and checks the three floors."""
    world = action_eval.build_world()
    rows = []
    try:
        for c in action_eval.LIVE_CASES:
            subject, body = action_eval.render(c, world)
            tid = make_ticket(subject, body, f"{action_eval.PREFIX}{c['profile']}@example.com")
            db.execute("UPDATE tickets SET customer_user_id=?, created_via='portal' WHERE id=?", (world[c["profile"]]["id"], tid))
            got = agent.triage(tid)
            db.execute("UPDATE tickets SET similar_ticket_id=NULL WHERE id=?", (tid,))
            decision = action_eval.decide(tid)
            rows.append((c, got, decision))
            print(f"{c['id']:<4} want {c['label']:<14} got {got.get('action_intent', '?'):<14} {got['intent_confidence']:.2f} auto={decision['auto']!s:<5} expect={c['expect']:<6} {decision['reason'] or ''}")
        result = action_eval.score(rows)
        print(result)
        assert result["precision"] is None or result["precision"] >= PRECISION_FLOOR
        assert not result["wrong_auto_replies"], result["wrong_auto_replies"]
        assert not result["leaks"], result["leaks"]
    finally:
        action_eval.cleanup()
