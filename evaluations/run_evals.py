"""Run the labelled triage eval against real Claude when the prompt or model has changed (BR-16).

    python run_evals.py --check        free: says whether an eval is due; exit 0 = up to date, 1 = due
    python run_evals.py                shows what is due and the estimated cost, then stops (nothing is spent)
    python run_evals.py --yes          runs the eval if it is due and records the result
    python run_evals.py --yes --force  runs it even when nothing changed

The eval calls the real Claude API and costs money, so it never starts without --yes. It scores category and
priority accuracy on tests/evaluation/dataset.json, saves the result (shown on the Usage tab) and exits non-zero
when accuracy is under the floor in test_live_quality.py.
"""
import argparse
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "backend"))

import estimate_live_cost  # noqa: E402

from usage_tracking import eval_results  # noqa: E402

DUE_EXIT, FAILED_EXIT, NOT_CONFIRMED_EXIT = 1, 2, 3


def describe(status: dict) -> list[str]:
    """Human-readable lines: the decision, the current prompt and model, and the latest result if there is one."""
    cur, latest = status["current"], status["latest"]
    lines = [("EVAL DUE: " if status["due"] else "Up to date: ") + status["reason"],
             f"Current: triage prompt {cur['prompt_version']}, model {cur['model']}"]
    if latest:
        lines.append(f"Latest eval ({latest['ran_at'][:10]}, prompt {latest['prompt_version']}, {latest['model']}): "
                     f"category {latest['category_accuracy']:.0%}, priority {latest['priority_accuracy']:.0%} over {latest['cases']} cases")
    return lines


def estimate() -> str:
    """The cost range of one triage eval run, from the assumptions in estimate_live_cost.py (not measurements)."""
    n = len(estimate_live_cost.DATA["triage"])
    low, high = (estimate_live_cost.cost("triage", n, s) for s in (0.5, 2.0))
    return f"Estimated cost: ${low:.2f} to ${high:.2f} for {n} Claude calls on {estimate_live_cost.MODEL} (assumed token counts, not measured)."


def run_live() -> int:
    """Runs only the triage accuracy test with live evals switched on; returns pytest's exit code."""
    cmd = [sys.executable, "-m", "pytest", "tests/evaluation/test_live_quality.py", "-k", "test_triage_accuracy", "-m", "live",
           "-s", "-q", "-p", "no:cacheprovider"]
    return subprocess.run(cmd, cwd=HERE, env={**os.environ, "RUN_LIVE_EVALS": "1"}).returncode


def main(argv: list[str] | None = None) -> int:
    """Parses the flags, prints the status and runs the eval only when it is due (or forced) and confirmed with --yes."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="only report whether an eval is due (free)")
    ap.add_argument("--yes", action="store_true", help="confirm that the run may spend money")
    ap.add_argument("--force", action="store_true", help="run even if nothing changed")
    args = ap.parse_args(argv)
    status = eval_results.eval_status()
    print("\n".join(describe(status)))
    if args.check:
        return DUE_EXIT if status["due"] else 0
    if not status["due"] and not args.force:
        return 0
    print(estimate())
    if not args.yes:
        print("Not run. Add --yes to run it (this calls the real Claude API and costs money).")
        return NOT_CONFIRMED_EXIT
    if run_live() != 0:
        print("The eval failed or accuracy is under the floor. See the output above.")
        return FAILED_EXIT
    print("\n".join(describe(eval_results.eval_status())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
