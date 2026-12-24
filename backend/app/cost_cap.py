"""The daily spending limit on automatic Claude analysis, and the check that every model in use has a price.

Only automatic analysis, batch, automatic replies, automatic drafts and live chat count (features auto_triage, auto_reply, auto_draft, reviewer, chat_classify); a person's own clicks are not capped.
The day is 00:00 to 24:00 UTC (05:30 to 05:30 IST).
"""
from usage_tracking.cost_calculator import PRICING

from . import config, db

FALLBACK_COST_USD = 0.02  # per ticket, used to project a batch when no automatic analysis has run yet
RECENT = 20


def spent_today() -> float:
    """Sums today's (UTC) cost of automatic analysis (batch results included), automatic replies, automatic drafts and live chat."""
    rows = db.query("SELECT COALESCE(SUM(cost_usd), 0) AS s FROM api_usage "
                    "WHERE feature IN ('auto_triage', 'auto_reply', 'auto_draft', 'reviewer', 'chat_classify') AND created_at >= CAST(CAST(SYSUTCDATETIME() AS DATE) AS DATETIME2)")
    return float(rows[0]["s"])


def reached() -> bool:
    """Tells whether today's automatic spend has hit the cap. Several tickets created in the same second can each
    pass this check before any cost is logged, so the cap can be exceeded by a few calls (cents)."""
    return spent_today() >= config.DAILY_AUTO_COST_CAP_USD


def per_ticket_estimate() -> float:
    """Averages the cost of the most recent automatic analyses, or a fixed guess when there are none."""
    rows = db.query(f"SELECT TOP ({RECENT}) cost_usd FROM api_usage WHERE feature='auto_triage' AND status='ok' ORDER BY id DESC")
    return sum(float(r["cost_usd"]) for r in rows) / len(rows) if rows else FALLBACK_COST_USD


def projected_batch(tickets: int) -> float:
    """Estimates what a batch of this many tickets will cost (half the live price)."""
    return tickets * per_ticket_estimate() * 0.5


def check_startup(model: str, auto_triage: bool, has_key: bool) -> None:
    """Stops the server with a clear message when automatic analysis is on, a key is set and the model has no price.
    Without a key, or with AUTO_TRIAGE off, no automatic call can happen, so it starts normally."""
    if auto_triage and has_key and model not in PRICING:
        raise RuntimeError(f"CLAUDE_MODEL '{model}' has no price in usage_tracking/cost_calculator.py PRICING, so the daily "
                           "cost cap cannot be enforced. Add its price, or set AUTO_TRIAGE=0.")
