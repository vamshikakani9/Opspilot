"""Builds the Markdown PR comment for a failed regression run from the job results and the JUnit reports.

Usage: regression_report.py <reports dir> <output file>. Reads NEEDS_JSON and RUN_URL from the environment; stdlib only.
"""
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "evaluations"))
import features  # noqa: E402  (maps each backend test file to a product feature)

MARKER = "<!-- opspilot-regression-report -->"
JOBS = ("backend", "lint", "frontend", "website")
MAX_PER_FEATURE = 15
MAX_LINE = 200


def clean(text: str) -> str:
    """Returns text safe inside inline code: one line, no backticks, no @-mentions, cut to a fixed length."""
    text = re.sub(r"\s+", " ", text or "").replace("`", "'").replace("@", "@\u200b").strip()
    return text[:MAX_LINE] + ("..." if len(text) > MAX_LINE else "")


def first_error_line(case: ET.Element) -> str:
    """Returns the first non-empty line of the failure message, or of its text when the message is empty."""
    node = case.find("failure")
    if node is None:
        node = case.find("error")
    if node is None:
        return ""
    for source in (node.get("message") or "", node.text or ""):
        for line in source.splitlines():
            if line.strip():
                return clean(line)
    return ""


def backend_file(classname: str) -> str:
    """Returns the test file name (such as test_portal.py) from a JUnit classname like tests.integration.test_portal.TestX."""
    for part in classname.split("."):
        if part.startswith("test_"):
            return part + ".py"
    return ""


def failing_cases(path: Path) -> list[tuple[str, str, str]]:
    """Returns (classname, test name, first error line) for every failed or errored test in one JUnit file."""
    out = []
    for case in ET.parse(path).getroot().iter("testcase"):
        if case.find("failure") is not None or case.find("error") is not None:
            out.append((case.get("classname") or "", case.get("name") or "", first_error_line(case)))
    return out


def load_status(reports: Path) -> dict:
    """Reads every status-<job>.json the jobs wrote (step outcomes such as tests and build)."""
    status = {}
    for f in reports.glob("status-*.json"):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            status[data["job"]] = data
        except (ValueError, KeyError):
            continue
    return status


def failed_jobs(needs: dict, status: dict) -> list[str]:
    """Lists what failed, naming 'build' when a frontend or website build step failed."""
    names = []
    for job in JOBS:
        if (needs.get(job) or {}).get("result") == "failure":
            names.append(job)
    for job in ("frontend", "website"):
        if status.get(job, {}).get("build") == "failure":
            names.append(f"build ({job})")
    return names


def group_failures(reports: Path) -> tuple[dict, list]:
    """Groups failing backend tests by feature; returns (feature -> items, items for tests with no feature)."""
    by_feature, unmapped = {}, []
    for f in sorted(reports.glob("*-junit.xml")):
        kind = f.name.split("-")[0]
        for classname, name, err in failing_cases(f):
            if kind == "backend":
                file = backend_file(classname)
                feature = features.feature_for(file, name) if file else None
                label = f"{file or classname}::{name}"
            else:
                feature, label = None, f"{kind}: {classname}::{name}" if classname else f"{kind}: {name}"
            item = (clean(label), err)
            (by_feature.setdefault(feature, []) if feature else unmapped).append(item)
    return by_feature, unmapped


def render_items(items: list) -> list[str]:
    """Renders failing tests as bullet lines, capped so one run cannot flood the comment."""
    lines = [f"- `{label}`" + (f" - `{err}`" if err else "") for label, err in items[:MAX_PER_FEATURE]]
    if len(items) > MAX_PER_FEATURE:
        lines.append(f"- ... and {len(items) - MAX_PER_FEATURE} more (see the run's test report)")
    return lines


def build(reports: Path, needs: dict, run_url: str) -> str:
    """Assembles the whole comment: failed jobs, failures by feature, lint lines and the closing sentence."""
    if not any((needs.get(job) or {}).get("result") == "failure" for job in JOBS):
        return f"{MARKER}\n✅ All regression checks pass. Earlier failures are fixed.\n"
    status = load_status(reports)
    by_feature, unmapped = group_failures(reports)
    failed = failed_jobs(needs, status)
    out = [MARKER, "## Regression tests failed", "", f"Run: {run_url}", ""]
    out.append("**Failed jobs:** " + (", ".join(failed) if failed else "none recorded (see the run)"))
    if by_feature or unmapped:
        out += ["", "### Failing tests by feature"]
        for key, items in sorted(by_feature.items()):
            out += ["", f"**Affects: {key} - {features.FEATURES[key]}**", *render_items(items)]
        if unmapped:
            out += ["", "**Affects: unmapped test**", *render_items(unmapped)]
    elif any(j in failed for j in ("backend", "frontend", "website")):
        out += ["", "No failing test was found in the reports: the job stopped before or outside the tests (install, database or build). See the run."]
    ruff = reports / "ruff.txt"
    if "lint" in failed and ruff.exists():
        lines = [clean(x) for x in ruff.read_text(encoding="utf-8", errors="replace").splitlines() if x.strip()][:10]
        out += ["", "### Lint (first lines)", *[f"- `{x}`" for x in lines]]
    out += ["", "This PR can't be merged until all checks pass.", ""]
    return "\n".join(out)


def main() -> None:
    """Writes the comment file from the reports folder and the job results given by the workflow."""
    reports, target = Path(sys.argv[1]), Path(sys.argv[2])
    needs = json.loads(os.environ.get("NEEDS_JSON", "{}"))
    target.write_text(build(reports, needs, os.environ.get("RUN_URL", "")), encoding="utf-8")


if __name__ == "__main__":
    main()
