"""Live assignment eval: the five held-out cases H1-H5 against real Claude. Spends money; never run without the owner's say-so.

Run:  $env:RUN_LIVE_EVALS = "1"; ..\\.venv\\Scripts\\python -m pytest tests/evaluation/test_live_assignment.py -m live -s
Needs a real ANTHROPIC_API_KEY. H1-H4 are one call each, H5 is two (the ticket and its control): 6 calls in all.
"""
import assign_eval
import pytest

from app import agent, db

pytestmark = pytest.mark.live


@pytest.fixture(autouse=True)
def _unlink_similar_tickets():
    """Clears similar_ticket_id on this eval's tickets before make_ticket deletes them (the column is a foreign key)."""
    yield
    db.execute("UPDATE tickets SET similar_ticket_id=NULL WHERE customer_email LIKE 'zz_assign_eval%'")


@pytest.mark.parametrize("case", assign_eval.HELD_OUT, ids=assign_eval.key)
def test_held_out_assignment_cases(case, make_ticket):
    """Claude's category, priority and assignee for each held-out case match the expected ones and obey the hard rules."""
    got, problems = assign_eval.run(case, make_ticket, agent.triage)
    print(f"\n[{case['id']}] {got}")
    assert not problems, problems
