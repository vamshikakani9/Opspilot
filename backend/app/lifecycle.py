"""BR-32: what happens to a ticket after a reply is sent. It waits for the customer, who confirms it is solved, reopens it,
or says nothing and it closes by itself after AUTO_CLOSE_MINUTES. Every change is one atomic UPDATE on stored times, so a
restart loses nothing and two runners cannot close the same ticket twice."""
import logging

from . import config, db

log = logging.getLogger("opspilot")
# Seconds until a waiting ticket closes (0 once due), null for any other ticket; the minutes come from config, never from a request.
CLOSE_SECONDS_SQL = ("(CASE WHEN t.status = 'waiting_customer' THEN CASE WHEN DATEDIFF(SECOND, SYSUTCDATETIME(), "
                     f"DATEADD(MINUTE, {int(config.AUTO_CLOSE_MINUTES)}, t.waiting_since)) < 0 THEN 0 ELSE DATEDIFF(SECOND, SYSUTCDATETIME(), "
                     f"DATEADD(MINUTE, {int(config.AUTO_CLOSE_MINUTES)}, t.waiting_since)) END END) AS auto_close_seconds_left")


def mark_replied(ticket_id: int, extra_sets: str = "", params: tuple = ()) -> None:
    """Moves a ticket whose reply was just sent to waiting_customer and stores when. A ticket with no customer account
    (typed by ops for an email) cannot confirm anything, so it is resolved by the person straight away. `extra_sets` adds columns to the same UPDATE."""
    db.execute("UPDATE tickets SET "
               "status = CASE WHEN customer_user_id IS NULL THEN 'resolved' ELSE 'waiting_customer' END, "
               "resolved_at = CASE WHEN customer_user_id IS NULL THEN SYSUTCDATETIME() ELSE NULL END, "
               "resolved_by = CASE WHEN customer_user_id IS NULL THEN 'person' ELSE NULL END, "
               "waiting_since = CASE WHEN customer_user_id IS NULL THEN NULL ELSE SYSUTCDATETIME() END"
               f"{extra_sets} WHERE id=?", (*params, ticket_id))


def solve_by_action(ticket_id: int | None, username: str) -> None:
    """Resolves a ticket that waits for the customer once the customer confirms an action offered on it (plan, address or invoice copy),
    as resolved by the customer, audited. A ticket that is not waiting, or no ticket at all (Account-page action), is left alone. Never raises."""
    if ticket_id is None:
        return
    try:
        if db.query("UPDATE tickets SET status='resolved', resolved_at=SYSUTCDATETIME(), resolved_by='customer' OUTPUT inserted.id AS id "
                    "WHERE id=? AND status='waiting_customer'", (ticket_id,)):
            db.audit(username, "ticket_solved_by_action", f"ticket={ticket_id}", ticket_id=ticket_id, outcome="Solved: the customer confirmed the change")
    except Exception as e:  # noqa: BLE001
        log.warning("solving after an action failed: %s: %s", type(e).__name__, e)


def close_due() -> int:
    """Resolves every waiting ticket older than AUTO_CLOSE_MINUTES as auto_close, audited, and returns how many. Never raises.
    The single UPDATE is the claim: a ticket the customer just confirmed or reopened is no longer waiting, so it is skipped."""
    try:
        rows = db.query("UPDATE tickets SET status='resolved', resolved_at=SYSUTCDATETIME(), resolved_by='auto_close' "
                        "OUTPUT inserted.id AS id WHERE status='waiting_customer' AND waiting_since <= DATEADD(MINUTE, ?, SYSUTCDATETIME())",
                        (-int(config.AUTO_CLOSE_MINUTES),))
        for r in rows:
            db.audit("system", "ticket_auto_closed", f"ticket={r['id']} after_minutes={config.AUTO_CLOSE_MINUTES}", ticket_id=r["id"],
                     outcome="Closed automatically: the customer did not reply")
        return len(rows)
    except Exception as e:  # noqa: BLE001
        log.warning("auto-close failed: %s: %s", type(e).__name__, e)
        return 0
