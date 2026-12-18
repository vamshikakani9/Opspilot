"""Turn raw test results into the dated Markdown report and the run history. Pure functions, no test running here."""
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import features

ICON = {"passed": "✅", "failed": "❌", "error": "❌", "skipped": "⏭️"}
LAYERS = ("unit", "integration", "evaluation")


def esc(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def bucket(outcome: str) -> str:
    return "failed" if outcome in ("failed", "error") else outcome


def counts(results: list[dict]) -> dict:
    c = {"total": len(results), "passed": 0, "failed": 0, "skipped": 0}
    for r in results:
        c[bucket(r["outcome"])] += 1
    return c


def row_status(c: dict) -> str:
    if c["failed"]:
        return "❌ FAIL"
    return "✅ PASS" if c["passed"] else "⏭️ SKIPPED"


def overall_status(backend: list[dict] | None, frontend: list[dict] | None) -> str:
    """FAIL if anything failed or nothing ran; PARTIAL if a suite did not run; otherwise PASS."""
    ran = [r for r in (backend, frontend) if r is not None]
    if any(counts(r)["failed"] for r in ran):
        return "FAIL"
    if backend is not None and counts(backend)["total"] == 0:
        return "FAIL"
    if backend is None or frontend is None:
        return "PARTIAL"
    return "PASS"


def by_group(results: list[dict], key: str) -> dict[str, list[dict]]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in results:
        groups[r[key]].append(r)
    return groups


def _fmt_secs(s: float) -> str:
    return f"{s:.1f}s" if s < 60 else f"{int(s // 60)}m {int(s % 60)}s"


def _test_name(r: dict) -> str:
    return r["nodeid"].split("tests/", 1)[-1] if "tests/" in r["nodeid"] else r["nodeid"]


def _test_lines(results: list[dict], name=_test_name) -> list[str]:
    lines = []
    for r in sorted(results, key=lambda r: (bucket(r["outcome"]) != "failed", name(r))):
        extra = f" ({esc(r['message'])})" if r["outcome"] != "passed" and r.get("message") else ""
        lines.append(f"- {ICON[r['outcome']]} `{esc(name(r))}`{extra}")
    return lines


def render_markdown(meta: dict, backend: list[dict] | None, frontend: list[dict] | None) -> str:
    """meta: started (datetime), duration (s), status, commit, dirty (bool), python, coverage (float|None),
    live (bool), frontend_note (str, why the frontend did not run)."""
    status = meta["status"]
    out = [f"# Test report: {meta['started']:%Y-%m-%d %H:%M:%S}", "",
           f"**Status: {ICON['failed'] if status == 'FAIL' else ICON['passed'] if status == 'PASS' else '⚠️'} {status}**"
           + {"PASS": "  (everything ran and passed; safe to deploy as far as tests go)",
              "FAIL": "  (do not deploy)",
              "PARTIAL": "  (part of the suite did not run; not a deploy approval)"}[status], ""]
    commit = meta.get("commit") or "unknown"
    out += ["| | |", "|---|---|",
            f"| Date | {meta['started']:%Y-%m-%d} |", f"| Time | {meta['started']:%H:%M:%S} |",
            f"| Duration | {_fmt_secs(meta['duration'])} |",
            f"| Commit | `{commit}`{' + uncommitted changes' if meta.get('dirty') else ''} |",
            f"| Python | {meta.get('python', '')} |",
            f"| Live Claude evals | {'RAN (spent API money)' if meta.get('live') else 'not run (need a key; shown as skipped)'} |"]
    if meta.get("coverage") is not None:
        out.append(f"| Backend line coverage | {meta['coverage']:.0f}% |")
    if meta.get("eval_note"):
        out.append(f"| Triage eval | {esc(meta['eval_note'])} |")
    out.append("")

    suites = []
    if backend is not None:
        for layer in LAYERS:
            part = [r for r in backend if r["layer"] == layer]
            if part:
                suites.append((f"Backend {layer}", part))
    if frontend is not None:
        suites.append(("Frontend", frontend))
    out += ["## Summary", "", "| Suite | Total | Passed | Failed | Skipped | Result |", "|---|---:|---:|---:|---:|---|"]
    for name, part in suites:
        c = counts(part)
        out.append(f"| {name} | {c['total']} | {c['passed']} | {c['failed']} | {c['skipped']} | {row_status(c)} |")
    if backend is None:
        out.append("| Backend | not run | | | | ⚠️ |")
    if frontend is None:
        out.append(f"| Frontend | not run | | | | ⚠️ {esc(meta.get('frontend_note', ''))} |")
    out.append("")

    failed = [r for r in (backend or []) + (frontend or []) if bucket(r["outcome"]) == "failed"]
    if failed:
        out += ["## Failures", ""]
        for r in failed:
            out += [f"### ❌ `{esc(_test_name(r))}`", "", f"Feature: **{r.get('feature', '')}**", "",
                    "```", (r.get("detail") or r.get("message") or "no detail").strip()[-2500:], "```", ""]

    if backend is not None:
        groups = by_group(backend, "feature")
        out += ["## Results by feature (backend)", "",
                "| Feature | What it covers | Tests | Passed | Failed | Skipped | Result |", "|---|---|---:|---:|---:|---:|---|"]
        for name, description in features.FEATURES.items():
            part = groups.get(name, [])
            if not part:
                out.append(f"| {name} | {esc(description)} | 0 | 0 | 0 | 0 | ⚠️ NO TESTS |")
                continue
            c = counts(part)
            out.append(f"| {name} | {esc(description)} | {c['total']} | {c['passed']} | {c['failed']} | {c['skipped']} | {row_status(c)} |")
        out.append("")

    if frontend is not None:
        groups = by_group(frontend, "feature")
        out += ["## Results by area (frontend)", "", "| Area | Tests | Passed | Failed | Skipped | Result |", "|---|---:|---:|---:|---:|---|"]
        for name, part in groups.items():
            c = counts(part)
            out.append(f"| {esc(name)} | {c['total']} | {c['passed']} | {c['failed']} | {c['skipped']} | {row_status(c)} |")
        out.append("")

    skipped = [r for r in (backend or []) + (frontend or []) if r["outcome"] == "skipped"]
    if skipped:
        reasons = by_group([{**r, "message": r.get("message") or "no reason given"} for r in skipped], "message")
        out += ["## Skipped tests", ""]
        for reason, part in reasons.items():
            out.append(f"- **{len(part)} skipped**: {esc(reason)}")
        out.append("")

    out += ["## Every test", ""]
    if backend is not None:
        groups = by_group(backend, "feature")
        for name in features.FEATURES:
            part = groups.get(name, [])
            if part:
                c = counts(part)
                out += [f"<details><summary><b>{name}</b>: {c['passed']}/{c['total']} passed"
                        + (f", {c['failed']} failed" if c["failed"] else "")
                        + (f", {c['skipped']} skipped" if c["skipped"] else "") + "</summary>", ""]
                out += _test_lines(part) + ["", "</details>", ""]
    if frontend is not None:
        out += ["<details><summary><b>frontend</b>: every test</summary>", ""]
        out += _test_lines(frontend, name=lambda r: f"{r['feature']} > {r.get('title') or r['nodeid']}") + ["", "</details>", ""]
    return "\n".join(out).rstrip() + "\n"


def report_filename(started: datetime, status: str) -> str:
    return f"{started:%Y-%m-%d_%H-%M-%S}_{status}.md"


def history_entry(meta: dict, backend: list[dict] | None, frontend: list[dict] | None, filename: str) -> dict:
    c = counts((backend or []) + (frontend or []))
    return {"date": f"{meta['started']:%Y-%m-%d}", "time": f"{meta['started']:%H:%M:%S}", "status": meta["status"],
            "passed": c["passed"], "failed": c["failed"], "skipped": c["skipped"], "total": c["total"],
            "commit": meta.get("commit") or "unknown", "dirty": bool(meta.get("dirty")),
            "live": bool(meta.get("live")), "report": filename}


def render_history(entries: list[dict]) -> str:
    out = ["# Test run history", "",
           "One row per run of `python evaluations/run_report.py`, newest first. Each report lists every test by feature.", "",
           "| Date | Time | Status | Passed | Failed | Skipped | Commit | Report |", "|---|---|---|---:|---:|---:|---|---|"]
    for e in sorted(entries, key=lambda e: (e["date"], e["time"]), reverse=True):
        icon = {"PASS": "✅", "FAIL": "❌"}.get(e["status"], "⚠️")
        commit = f"`{e['commit']}`" + (" +dirty" if e.get("dirty") else "")
        out.append(f"| {e['date']} | {e['time']} | {icon} {e['status']} | {e['passed']} | {e['failed']} | {e['skipped']} "
                   f"| {commit} | [{e['report']}]({e['report']}) |")
    return "\n".join(out) + "\n"


def record_run(reports_dir: Path, meta: dict, backend, frontend) -> Path:
    """Write the dated report, append to history.json and regenerate HISTORY.md. Returns the report path."""
    reports_dir.mkdir(parents=True, exist_ok=True)
    name = report_filename(meta["started"], meta["status"])
    path = reports_dir / name
    path.write_text(render_markdown(meta, backend, frontend), encoding="utf-8")
    log = reports_dir / "history.json"
    entries = json.loads(log.read_text(encoding="utf-8")) if log.exists() else []
    entries.append(history_entry(meta, backend, frontend, name))
    log.write_text(json.dumps(entries, indent=1), encoding="utf-8")
    (reports_dir / "HISTORY.md").write_text(render_history(entries), encoding="utf-8")
    return path
