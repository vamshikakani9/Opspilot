"""Usage analytics: token consumption, API cost, latency and errors.

- API:  GET /api/usage/summary?days=30  (router mounted in app/main.py)
- CLI:  python -m usage_tracking.usage_dashboard [days]   (run from backend/)
"""
import sys

from fastapi import APIRouter

from app import db

router = APIRouter(prefix="/api/usage", tags=["usage"])


def summary(days: int = 30) -> dict:
    """Builds the usage numbers for the last `days` days: totals, per feature (with the input/output token split), per day (and per day and feature), and tickets created."""
    where = "WHERE created_at >= DATEADD(DAY, -?, SYSUTCDATETIME())"
    totals = db.query(
        "SELECT COUNT(*) AS requests, ISNULL(SUM(input_tokens),0) AS input_tokens, "
        "ISNULL(SUM(output_tokens),0) AS output_tokens, ISNULL(SUM(cache_read_tokens),0) AS cache_read_tokens, "
        "ISNULL(SUM(total_tokens),0) AS total_tokens, ISNULL(CAST(SUM(cost_usd) AS FLOAT),0) AS cost_usd, "
        "ISNULL(AVG(latency_ms),0) AS avg_latency_ms, ISNULL(SUM(CASE WHEN status='error' THEN 1 ELSE 0 END),0) AS errors "
        f"FROM api_usage {where}", (days,))[0]
    by_feature = db.query(
        "SELECT feature, COUNT(*) AS requests, SUM(total_tokens) AS total_tokens, "
        "ISNULL(SUM(input_tokens),0) AS input_tokens, ISNULL(SUM(output_tokens),0) AS output_tokens, "
        "CAST(SUM(cost_usd) AS FLOAT) AS cost_usd, AVG(latency_ms) AS avg_latency_ms, "
        f"SUM(CASE WHEN status='error' THEN 1 ELSE 0 END) AS errors FROM api_usage {where} "
        "GROUP BY feature ORDER BY cost_usd DESC", (days,))
    by_model = db.query(
        "SELECT model, COUNT(*) AS requests, SUM(total_tokens) AS total_tokens, "
        f"CAST(SUM(cost_usd) AS FLOAT) AS cost_usd FROM api_usage {where} GROUP BY model ORDER BY cost_usd DESC", (days,))
    daily = db.query(
        "SELECT CAST(created_at AS DATE) AS day, COUNT(*) AS requests, SUM(total_tokens) AS total_tokens, "
        f"CAST(SUM(cost_usd) AS FLOAT) AS cost_usd FROM api_usage {where} "
        "GROUP BY CAST(created_at AS DATE) ORDER BY day", (days,))
    for r in daily:
        r["day"] = str(r["day"])
    daily_by_feature = db.query(
        "SELECT CAST(created_at AS DATE) AS day, feature, CAST(SUM(cost_usd) AS FLOAT) AS cost_usd "
        f"FROM api_usage {where} GROUP BY CAST(created_at AS DATE), feature ORDER BY day", (days,))
    for r in daily_by_feature:
        r["day"] = str(r["day"])
    tickets_created = db.query("SELECT COUNT(*) AS n FROM tickets " + where, (days,))[0]["n"]
    recent_errors = db.query(
        "SELECT TOP 10 created_at, feature, model, error FROM api_usage WHERE status='error' ORDER BY id DESC")
    for r in recent_errors:
        r["created_at"] = str(r["created_at"])
    return {"days": days, "totals": totals, "by_feature": by_feature, "by_model": by_model,
            "daily": daily, "recent_errors": recent_errors,
            "daily_by_feature": daily_by_feature, "tickets_created": tickets_created}


@router.get("/summary")
def summary_endpoint(days: int = 30):
    return summary(days)


def _print(s: dict) -> None:
    t = s["totals"]
    print(f"\nOpsPilot API usage, last {s['days']} days")
    print(f"  requests {t['requests']}   errors {t['errors']}   avg latency {t['avg_latency_ms']:.0f} ms")
    print(f"  tokens   in {t['input_tokens']:,}  out {t['output_tokens']:,}  cache-read {t['cache_read_tokens']:,}  total {t['total_tokens']:,}")
    print(f"  cost     ${t['cost_usd']:.4f}\n")
    print(f"  {'feature':<12}{'requests':>9}{'tokens':>12}{'cost':>11}{'avg ms':>9}{'errors':>8}")
    for r in s["by_feature"]:
        print(f"  {r['feature']:<12}{r['requests']:>9}{r['total_tokens']:>12,}{'$' + format(r['cost_usd'], '.4f'):>11}{r['avg_latency_ms']:>9}{r['errors']:>8}")
    print()


if __name__ == "__main__":
    _print(summary(int(sys.argv[1]) if len(sys.argv) > 1 else 30))
