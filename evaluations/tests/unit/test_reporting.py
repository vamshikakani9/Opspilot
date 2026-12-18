"""The feature map and the dated Markdown report (pure logic, no database)."""
import json
from datetime import datetime
from pathlib import Path

import pytest

import features
import reporting

TESTS = Path(__file__).resolve().parents[1]
WHEN = datetime(2026, 12, 18, 14, 5, 33)


def res(outcome="passed", feature="tickets", layer="unit", name="tests/unit/test_x.py::test_a", message="", detail=""):
    return {"nodeid": name, "feature": feature, "layer": layer, "live": False, "outcome": outcome,
            "duration": 0.1, "message": message, "detail": detail}


def meta(status="PASS", **extra):
    return {"started": WHEN, "duration": 12.3, "status": status, "commit": "abc1234", "dirty": False,
            "python": "3.12", "coverage": 95.2, "live": False, "frontend_note": "", **extra}


# ------------------------------------------------------------------ feature map
def test_every_test_file_is_assigned_to_a_feature():
    files = {p.name for p in TESTS.rglob("test_*.py")}
    assert files - set(features.FILE_FEATURE) == set(), "add new test files to FILE_FEATURE in features.py"
    assert set(features.FILE_FEATURE) - files == set(), "features.py lists a test file that no longer exists"


def test_every_feature_has_at_least_one_test_file_or_rule():
    used = set(features.FILE_FEATURE.values()) | {f for rules in features.RULES.values() for _, f in rules}
    assert set(features.FEATURES) - used == set()


@pytest.mark.parametrize("filename,test,expected", [
    ("test_api.py", "test_create_ticket", "tickets"),
    ("test_api.py", "test_approve_delivers_edited_draft_and_resolves_ticket", "approval"),
    ("test_api.py", "test_document_upload_requires_a_file", "documents"),
    ("test_api.py", "test_outbox_endpoint_lists_delivered_reply", "audit_outbox"),
    ("test_api.py", "test_usage_summary_shape", "usage"),
    ("test_agent_flow.py", "test_triage_stores_classification_and_prompt_version", "triage"),
    ("test_agent_flow.py", "test_agent_can_never_send_a_reply", "safety"),
    ("test_agent_flow.py", "test_draft_is_saved_pending_and_grounded_in_docs", "drafting"),
    ("test_hooks.py", "test_draft_is_trimmed", "drafting"),
    ("test_hooks.py", "test_send_and_approve_tools_are_blocked[send_email]", "safety"),
    ("test_models_and_validation.py", "test_zero_usage_costs_nothing", "usage"),
    ("test_models_and_validation.py", "test_invalid_emails[x]", "tickets"),
    ("test_search.py", "test_anything", "search"),
])
def test_feature_for_picks_the_right_feature(filename, test, expected):
    assert features.feature_for(filename, test) == expected


def test_an_unmapped_file_has_no_feature():
    assert features.feature_for("test_brand_new.py", "test_x") is None


# ------------------------------------------------------------------ status logic
def test_status_pass_fail_partial():
    ok, bad = [res()], [res("failed")]
    assert reporting.overall_status(ok, ok) == "PASS"
    assert reporting.overall_status(bad, ok) == "FAIL"
    assert reporting.overall_status(ok, bad) == "FAIL"
    assert reporting.overall_status([res("error")], ok) == "FAIL"
    assert reporting.overall_status(ok, None) == "PARTIAL"
    assert reporting.overall_status(None, ok) == "PARTIAL"
    assert reporting.overall_status([], ok) == "FAIL", "zero tests must never look like a pass"


def test_skipped_tests_do_not_fail_the_run_but_do_not_count_as_passes():
    rs = [res(), res("skipped")]
    assert reporting.overall_status(rs, [res()]) == "PASS"
    assert reporting.counts(rs) == {"total": 2, "passed": 1, "failed": 0, "skipped": 1}
    assert reporting.row_status(reporting.counts([res("skipped")])) == "⏭️ SKIPPED"


def test_a_failure_beats_everything_in_the_row_status():
    assert reporting.row_status(reporting.counts([res(), res("failed")])) == "❌ FAIL"


# ------------------------------------------------------------------ the markdown
def test_report_has_date_status_and_feature_table():
    md = reporting.render_markdown(meta(), [res(), res(feature="search")], [res(feature="App shell", layer="frontend")])
    assert "# Test report: 2026-12-18 14:05:33" in md
    assert "Status: ✅ PASS" in md and "`abc1234`" in md and "95%" in md
    assert "| tickets |" in md and "| search |" in md
    assert "## Results by area (frontend)" in md and "| App shell |" in md


def test_features_without_tests_are_flagged_not_hidden():
    md = reporting.render_markdown(meta(), [res()], [res(feature="x", layer="frontend")])
    assert "| triage | " in md and "NO TESTS" in md


def test_failures_are_listed_first_with_their_detail():
    bad = res("failed", name="tests/unit/test_x.py::test_boom", message="assert 1 == 2", detail="E assert 1 == 2\nline 9")
    md = reporting.render_markdown(meta("FAIL"), [res(), bad], [res(layer="frontend", feature="a")])
    assert "Status: ❌ FAIL" in md and "do not deploy" in md
    assert md.index("## Failures") < md.index("## Results by feature")
    assert "test_boom" in md and "E assert 1 == 2" in md


def test_partial_runs_say_so_and_give_the_reason():
    md = reporting.render_markdown(meta("PARTIAL", frontend_note="npm is not installed"), [res()], None)
    assert "PARTIAL" in md and "not a deploy approval" in md and "npm is not installed" in md


def test_live_evals_are_reported_as_skipped_with_the_reason():
    live = res("skipped", feature="ai_quality", message="live eval: set RUN_LIVE_EVALS=1 and a real key")
    md = reporting.render_markdown(meta(), [res(), live], [res(layer="frontend", feature="a")])
    assert "## Skipped tests" in md and "live eval: set RUN_LIVE_EVALS=1" in md
    assert "not run (need a key; shown as skipped)" in md


def test_pipes_in_test_names_cannot_break_the_tables():
    md = reporting.render_markdown(meta(), [res(name="tests/unit/test_x.py::test_a[a|b]")], [res(layer="frontend", feature="a|b")])
    assert "a\\|b" in md


# ------------------------------------------------------------------ files and history
def test_filename_has_date_time_and_status():
    assert reporting.report_filename(WHEN, "FAIL") == "2026-12-18_14-05-33_FAIL.md"


def test_record_run_writes_the_report_and_an_ordered_history(tmp_path):
    first = reporting.record_run(tmp_path, meta("PASS"), [res()], [res(layer="frontend", feature="a")])
    later = {**meta("FAIL"), "started": datetime(2026, 12, 19, 9, 0, 0)}
    reporting.record_run(tmp_path, later, [res("failed")], [res(layer="frontend", feature="a")])

    assert first.name == "2026-12-18_14-05-33_PASS.md" and first.read_text(encoding="utf-8").startswith("# Test report")
    assert (tmp_path / "2026-12-19_09-00-00_FAIL.md").exists()
    history = (tmp_path / "HISTORY.md").read_text(encoding="utf-8")
    rows = [line for line in history.splitlines() if line.startswith("| 2026")]
    assert len(rows) == 2 and "2026-12-19" in rows[0] and "FAIL" in rows[0] and "2026-12-18" in rows[1]
    assert "[2026-12-18_14-05-33_PASS.md](2026-12-18_14-05-33_PASS.md)" in history
    assert len(json.loads((tmp_path / "history.json").read_text(encoding="utf-8"))) == 2


def test_same_second_runs_with_different_status_do_not_overwrite_each_other(tmp_path):
    reporting.record_run(tmp_path, meta("PASS"), [res()], [res(layer="frontend", feature="a")])
    reporting.record_run(tmp_path, meta("FAIL"), [res("failed")], [res(layer="frontend", feature="a")])
    assert len(list(tmp_path.glob("*.md"))) == 3  # two reports + HISTORY.md
