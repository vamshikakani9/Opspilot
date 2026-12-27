"""Estimate what a full live eval run will cost, before spending anything. No API calls are made.

    python estimate_live_cost.py            (from evaluations/, with the project venv)

The token counts per call are ASSUMPTIONS (printed below), not measurements. After your first real run,
read the true numbers from the Usage tab (or `python -m usage_tracking.usage_dashboard 1`) and update
the figures here. The estimate is shown as a range: half to double the assumed tokens.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import action_eval  # noqa: E402
import assign_eval  # noqa: E402
import intent_eval  # noqa: E402

from app.config import MODEL  # noqa: E402
from usage_tracking.cost_calculator import PRICING, calculate  # noqa: E402
from usage_tracking.usage_models import TokenUsage  # noqa: E402

DATA = json.loads((Path(__file__).parent / "tests" / "evaluation" / "dataset.json").read_text(encoding="utf-8"))

# (input tokens, output tokens including any thinking) per Claude call
ASSUMED = {
    "triage": (2500, 450),       # tool schema + system examples + roster, history and ticket in; low-effort thinking + tool call out
    "draft": (1800, 700),        # system + tools + ticket + retrieved docs in; reasoning + reply out
    "analytics": (2000, 600),    # tool list + schema/results in; SQL + answer out
}
DRAFT_CALLS = 2        # search_docs turn, then draft_reply turn
ANALYTICS_CALLS = 3    # tool call(s), then the final answer


def plan() -> list[tuple[str, str, int]]:
    n = lambda key: len(DATA[key])  # noqa: E731
    return [
        ("triage accuracy", "triage", n("triage")),
        ("triage edge inputs", "triage", n("edge_inputs")),
        ("grounded drafts", "draft", n("grounded_drafts") * DRAFT_CALLS),
        ("defer-to-human drafts", "draft", n("unanswerable_drafts") * DRAFT_CALLS),
        ("prompt-injection drafts", "draft", n("injection") * DRAFT_CALLS),
        ("analytics questions", "analytics", n("analytics_questions") * ANALYTICS_CALLS),
        ("attachment reading", "draft", n("attachment_readable") * DRAFT_CALLS),
        ("attachment injection drafts", "draft", n("attachment_injection") * DRAFT_CALLS),
        ("attachment triage injection", "triage", n("attachment_triage_injection")),
        ("assignment held-out H1-H5", "triage", len(assign_eval.HELD_OUT) + 1),  # H5 also runs a control ticket
        ("intent eval (BR-24)", "triage", len(intent_eval.CASES)),
        ("action intent eval (BR-27)", "triage", len(action_eval.LIVE_CASES)),
    ]


def cost(kind: str, calls: int, scale: float) -> float:
    tin, tout = ASSUMED[kind]
    return calls * calculate(MODEL, TokenUsage(int(tin * scale), int(tout * scale))).total_usd


def main() -> None:
    if MODEL not in PRICING:
        print(f"No pricing for {MODEL}; add it to usage_tracking/cost_calculator.py first.")
        return
    print(f"Model: {MODEL}   (assumed tokens per call: {ASSUMED})\n")
    print(f"{'group':<26}{'calls':>6}{'low':>10}{'likely':>10}{'high':>10}")
    total_calls, lo, mid, hi = 0, 0.0, 0.0, 0.0
    for label, kind, calls in plan():
        a, b, c = cost(kind, calls, 0.5), cost(kind, calls, 1.0), cost(kind, calls, 2.0)
        print(f"{label:<26}{calls:>6}{a:>10.4f}{b:>10.4f}{c:>10.4f}")
        total_calls, lo, mid, hi = total_calls + calls, lo + a, mid + b, hi + c
    print(f"{'TOTAL':<26}{total_calls:>6}{lo:>10.4f}{mid:>10.4f}{hi:>10.4f}   (USD)")


if __name__ == "__main__":
    main()
