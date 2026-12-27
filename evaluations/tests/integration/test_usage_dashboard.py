"""Dashboard aggregates computed from known api_usage rows."""
import pytest

from app import db
from usage_tracking import usage_dashboard

INSERT = ("INSERT api_usage (feature, model, input_tokens, output_tokens, total_tokens, cost_usd, latency_ms, status, error) "
          "VALUES (?,?,?,?,?,?,?,?,?)")


@pytest.fixture
def rows():
    db.execute(INSERT, ("eval_dash", "claude-sonnet-5-5", 100, 50, 150, 0.001, 100, "ok", None))
    db.execute(INSERT, ("eval_dash", "claude-sonnet-5-5", 200, 100, 300, 0.002, 300, "ok", None))
    db.execute(INSERT, ("eval_dash", "claude-sonnet-5-5", 0, 0, 0, 0, 50, "error", "RateLimitError: boom"))


def _feature(summary, name="eval_dash"):
    return next(r for r in summary["by_feature"] if r["feature"] == name)


def test_summary_aggregates_by_feature(rows):
    f = _feature(usage_dashboard.summary(1))
    assert f["requests"] == 3 and f["total_tokens"] == 450 and f["errors"] == 1
    assert f["cost_usd"] == pytest.approx(0.003) and f["avg_latency_ms"] == 150


def test_totals_include_the_new_rows(rows):
    t = usage_dashboard.summary(1)["totals"]
    assert t["requests"] >= 3 and t["errors"] >= 1 and t["total_tokens"] >= 450


def test_recent_errors_lists_the_failure(rows):
    assert any(e["error"] == "RateLimitError: boom" for e in usage_dashboard.summary(1)["recent_errors"])


def test_daily_and_model_breakdowns(rows):
    s = usage_dashboard.summary(1)
    assert s["daily"] and s["daily"][-1]["requests"] >= 3
    assert any(m["model"] == "claude-sonnet-5-5" for m in s["by_model"])


def test_endpoint_matches_function(rows, lead_api):
    body = lead_api.get("/api/usage/summary", params={"days": 1}).json()
    assert _feature(body)["requests"] == 3


def test_empty_window_is_all_zeros(side_effect_cleanup):
    s = usage_dashboard.summary(0)
    assert s["totals"]["requests"] == 0 and s["by_feature"] == [] and s["totals"]["cost_usd"] == 0


def test_cli_table_prints(rows, capsys):
    usage_dashboard._print(usage_dashboard.summary(1))
    out = capsys.readouterr().out
    assert "eval_dash" in out and "requests" in out


def test_summary_has_the_extra_fields_the_usage_charts_need(rows):
    """By-feature rows carry the input/output token split, the per-day-per-feature cost and the ticket count are present."""
    s = usage_dashboard.summary(1)
    f = _feature(s)
    assert f["input_tokens"] == 300 and f["output_tokens"] == 150
    day_rows = [r for r in s["daily_by_feature"] if r["feature"] == "eval_dash"]
    assert day_rows and abs(sum(r["cost_usd"] for r in day_rows) - 0.003) < 1e-9
    assert isinstance(s["tickets_created"], int) and s["tickets_created"] >= 0
