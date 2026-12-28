"""Read-only "At a glance" numbers for the Analytics page: fixed queries run as the read-only database user, no AI call."""
import datetime

import pyodbc
from fastapi import APIRouter, Depends

from . import auth
from .config import DB_CONN

router = APIRouter(prefix="/api/analytics", tags=["analytics"])
RO_USER = "opspilot_ro"
CATEGORIES = ("Billing", "Account", "Shipping", "Technical", "Other")
HANDLED = ("Answered by AI", "Self-service", "Handled by a person")
DAYS = 7

# Every query is a fixed SELECT with no user input; each runs as opspilot_ro, which cannot write.
SQL_CATEGORIES = "SELECT ISNULL(category, 'other') AS category, COUNT(*) AS n FROM tickets GROUP BY ISNULL(category, 'other')"
SQL_HANDLED = (
    "SELECT x.how, COUNT(*) AS n FROM (SELECT CASE "
    "WHEN t.action_intent IS NOT NULL AND t.action_intent <> 'none' AND t.auto_reply_state = 'sent' THEN 'self' "
    "WHEN t.auto_reply_state = 'sent' THEN 'ai' "
    # a person handled it only when a reply that is not the AI's own was actually sent; a ticket closed with no sent reply is counted apart
    "WHEN EXISTS (SELECT 1 FROM replies r WHERE r.ticket_id = t.id AND r.status = 'sent' AND ISNULL(r.source, '') <> 'ai') THEN 'person' "
    "ELSE 'closed' END AS how "
    "FROM tickets t WHERE t.status IN ('resolved', 'waiting_customer') OR t.auto_reply_state = 'sent') x GROUP BY x.how")
SQL_OPEN_BY_MEMBER = (
    "SELECT m.display_name AS name, COUNT(t.id) AS n FROM team_members m "
    "LEFT JOIN tickets t ON t.assigned_to = m.user_id AND t.status <> 'resolved' GROUP BY m.user_id, m.display_name ORDER BY m.display_name")
SQL_UNASSIGNED = "SELECT COUNT(*) AS n FROM tickets WHERE assigned_to IS NULL AND status <> 'resolved'"
SQL_PER_DAY = (
    "SELECT CAST(created_at AS DATE) AS day, COUNT(*) AS n FROM tickets "
    "WHERE created_at >= DATEADD(DAY, -6, CAST(SYSUTCDATETIME() AS DATE)) GROUP BY CAST(created_at AS DATE)")
SQL_TODAY = "SELECT CAST(SYSUTCDATETIME() AS DATE) AS today"
# Photo checks: counts only, from a view that exposes no customer, photo or wording (usable = a photo the AI could judge).
SQL_PHOTO = ("SELECT COUNT(*) AS checks, SUM(CASE WHEN image_quality = 'good' THEN 1 ELSE 0 END) AS usable, "
             "SUM(CASE WHEN image_quality = 'good' AND likely_cause = 'manufacturing_defect' THEN 1 ELSE 0 END) AS defect, "
             "SUM(CASE WHEN status = 'confirmed' THEN 1 ELSE 0 END) AS confirmed, SUM(CASE WHEN status = 'overridden' THEN 1 ELSE 0 END) AS overridden "
             "FROM photo_check_stats_v")
QUERIES = (SQL_CATEGORIES, SQL_HANDLED, SQL_OPEN_BY_MEMBER, SQL_UNASSIGNED, SQL_PER_DAY, SQL_TODAY, SQL_PHOTO)


def _run_all(queries: tuple[str, ...]) -> list[list[dict]]:
    """Runs fixed SELECTs as the read-only user, one connection for all, and always leaves the impersonation.
    Fails closed: if the read-only user is missing, nothing runs."""
    out = []
    with pyodbc.connect(DB_CONN, autocommit=True) as c:
        cur = c.cursor()
        cur.execute(f"EXECUTE AS USER = '{RO_USER}'")
        try:
            for sql in queries:
                cur.execute(sql)
                cols = [d[0] for d in cur.description]
                out.append([dict(zip(cols, r, strict=True)) for r in cur.fetchall()])
        finally:
            try:
                cur.execute("REVERT")
            except pyodbc.Error:
                pass
    return out


def _pct(part: int, whole: int) -> int | None:
    """Returns part as a whole-number percent of whole, or None when there is nothing to divide by."""
    return round(100 * part / whole) if whole else None


def photo_checks(row: dict) -> dict:
    """Shapes the Photo checks tile: how many checks, the share that looked like a manufacturing defect, and staff decisions (confirmed vs overridden)."""
    n, usable, defect, ok, no = (int(row[k] or 0) for k in ("checks", "usable", "defect", "confirmed", "overridden"))
    return {"count": n, "pct_defect": _pct(defect, usable), "decided": ok + no, "pct_confirmed": _pct(ok, ok + no), "pct_overridden": _pct(no, ok + no)}


def build() -> dict:
    """Builds the overview datasets (categories, how handled, open per team member, tickets per day) with plain names.
    "Handled by a person" counts only tickets with a sent human reply; tickets closed with none are returned as closed_without_reply."""
    cats, handled, members, unassigned, per_day, today, photo = _run_all(QUERIES)
    by_cat = {c: 0 for c in CATEGORIES}
    for r in cats:
        name = str(r["category"]).strip().title()
        by_cat[name if name in by_cat else "Other"] += r["n"]
    how = {"ai": 0, "self": 0, "person": 0, "closed": 0}
    for r in handled:
        how[r["how"]] += r["n"]
    counts = {str(r["day"]): r["n"] for r in per_day}
    end = today[0]["today"]
    days = [(end - datetime.timedelta(days=i)).isoformat() for i in range(DAYS - 1, -1, -1)]
    return {
        "total_tickets": sum(by_cat.values()),
        "categories": [{"name": c, "count": n} for c, n in by_cat.items() if n],
        "handled": [{"name": HANDLED[i], "count": how[k]} for i, k in enumerate(("ai", "self", "person"))],
        "closed_without_reply": how["closed"],   # resolved with no sent reply (for example closed by the lead): in the API only, not in the chart
        "open_by_member": [{"name": r["name"], "count": r["n"]} for r in members] + [{"name": "Unassigned", "count": unassigned[0]["n"]}],
        "per_day": [{"day": d, "count": counts.get(d, 0)} for d in days],
        "photo_checks": photo_checks(photo[0]),
    }


@router.get("/overview", dependencies=[Depends(auth.require_lead)])
def overview() -> dict:
    """Returns the At-a-glance datasets for the Analytics page; read-only and free (no AI call)."""
    return build()
