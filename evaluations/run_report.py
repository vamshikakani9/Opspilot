"""Run every test and write a dated Markdown report. Use this before any deployment.

    python run_report.py                 backend + frontend, free, no Claude calls
    python run_report.py --skip-frontend backend only (the result is PARTIAL, not a deploy approval)
    python run_report.py --live          also run the live Claude evals (spends money; asks first)

Writes reports/<date>_<time>_<PASS|FAIL|PARTIAL>.md and updates reports/HISTORY.md.
Exit code: 0 = PASS, 1 = FAIL, 2 = PARTIAL (a suite did not run). Only 0 means the tests allow a deployment.
"""
import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import run_evals

import reporting

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REPORTS = HERE / "reports"


def git_info() -> tuple[str, bool]:
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
        dirty = bool(subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip())
        return commit, dirty
    except (OSError, subprocess.CalledProcessError):
        return "unknown", False


def run_backend(tmp: Path, live: bool) -> tuple[list[dict] | None, float | None, str]:
    results, cov = tmp / "results.json", tmp / "coverage.json"
    cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--results-json={results}",
           f"--cov={ROOT / 'backend'}", f"--cov={ROOT / 'mcp_server'}", f"--cov={ROOT / 'db'}", f"--cov-report=json:{cov}"]
    env = {**os.environ, **({"RUN_LIVE_EVALS": "1"} if live else {})}
    proc = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True, env=env)
    if not results.exists():  # pytest could not even collect (e.g. an unmapped test file)
        return None, None, (proc.stdout + proc.stderr)[-1500:]
    percent = None
    if cov.exists():
        percent = json.loads(cov.read_text(encoding="utf-8")).get("totals", {}).get("percent_covered")
    return json.loads(results.read_text(encoding="utf-8")), percent, ""


def run_frontend(tmp: Path) -> tuple[list[dict] | None, str]:
    npm = shutil.which("npm")
    if not npm:
        return None, "npm is not installed"
    out = tmp / "frontend.json"
    proc = subprocess.run([npm, "test", "--", "--reporter=json", f"--outputFile={out}"], cwd=ROOT / "frontend",
                          capture_output=True, text=True)
    if not out.exists():
        return None, "vitest produced no results: " + (proc.stdout + proc.stderr)[-300:].replace("\n", " ")
    results = []
    for file in json.loads(out.read_text(encoding="utf-8")).get("testResults", []):
        for t in file.get("assertionResults", []):
            outcome = {"passed": "passed", "failed": "failed"}.get(t.get("status"), "skipped")
            area = (t.get("ancestorTitles") or [Path(file["name"]).name])[0]
            msg = "\n".join(t.get("failureMessages") or [])
            results.append({"nodeid": f"{Path(file['name']).name}::{t.get('title')}", "feature": area, "layer": "frontend",
                            "live": False, "outcome": outcome, "duration": (t.get("duration") or 0) / 1000,
                            "title": t.get("title", ""), "message": msg.splitlines()[0][:300] if msg else "",
                            "detail": msg[-3000:]})
    return results, ""


def eval_note() -> str:
    """One line saying whether the live triage eval is due (prompt or model changed). Informational: it never changes
    the PASS/FAIL status, because the eval needs a real key and costs money (run_evals.py runs it)."""
    try:
        s = run_evals.eval_results.eval_status()
    except Exception as e:
        return f"status unavailable ({type(e).__name__})"
    return ("DUE: " if s["due"] else "up to date: ") + s["reason"] + (" Run `python run_evals.py --yes`." if s["due"] else "")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--skip-frontend", action="store_true")
    ap.add_argument("--live", action="store_true", help="also run live Claude evals (costs money)")
    ap.add_argument("--yes", action="store_true", help="do not ask for confirmation before --live")
    args = ap.parse_args()

    if args.live and not args.yes:
        print("Live evals call the real Claude API and spend money (see estimate_live_cost.py).")
        if input("Type 'yes' to continue: ").strip().lower() != "yes":
            print("Cancelled.")
            return 2

    started, t0 = datetime.now(), time.time()
    commit, dirty = git_info()
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        print("Running backend tests (unit, integration, offline evals)...")
        backend, coverage, backend_err = run_backend(tmp, args.live)
        frontend, note = None, "skipped with --skip-frontend"
        if not args.skip_frontend:
            print("Running frontend tests...")
            frontend, note = run_frontend(tmp)

    if backend is None:
        print("Backend tests could not run:\n" + backend_err)
        return 1

    meta = {"started": started, "duration": time.time() - t0, "commit": commit, "dirty": dirty,
            "python": platform.python_version(), "coverage": coverage, "live": args.live, "frontend_note": note}
    meta["status"] = reporting.overall_status(backend, frontend)
    meta["eval_note"] = eval_note()
    path = reporting.record_run(REPORTS, meta, backend, frontend)

    b, f = reporting.counts(backend), (reporting.counts(frontend) if frontend is not None else None)
    print(f"\nBackend : {b['passed']} passed, {b['failed']} failed, {b['skipped']} skipped")
    print("Frontend: " + (f"{f['passed']} passed, {f['failed']} failed, {f['skipped']} skipped" if f else f"not run ({note})"))
    print(f"STATUS  : {meta['status']}")
    print(f"Triage eval: {meta['eval_note']}")
    print(f"Report  : {path}")
    print(f"History : {REPORTS / 'HISTORY.md'}")
    return {"PASS": 0, "FAIL": 1, "PARTIAL": 2}[meta["status"]]


if __name__ == "__main__":
    sys.exit(main())
