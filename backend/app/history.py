"""A customer's earlier tickets, for the drafting agent's get_customer_history and get_ticket tools.

Read-only and scoped to one customer: the customer is always the one on the ticket being drafted (found here by
ticket id, never taken from what Claude asks for), so one customer's tickets can never be shown while drafting for
another. The customer's email is used to match tickets but is never returned. All text is masked with redact_pii and
wrapped as data, because earlier tickets were written by the customer."""
import re

from security import redaction, untrusted

from . import db

MAX_HISTORY = 10  # newest earlier tickets listed, to keep the result small
MAX_REFERENCES = 6
# order/invoice style references: #88213, INV-20931, "order 70452", "invoice no. 1234"
_REFERENCE = re.compile(r"#\d{3,}|\b[A-Z]{2,5}-\d{2,}\b|\b(?:order|invoice|ticket|reference|ref)\s*(?:no\.?|number|nr\.?)?\s*#?\s*\d{3,}\b", re.I)


def same_customer(ticket_id: int, other_id: int) -> bool:
    """Tells whether two tickets belong to the same customer (matching email, ignoring case)."""
    rows = db.query("SELECT id, customer_email FROM tickets WHERE id IN (?, ?)", (ticket_id, other_id))
    emails = {r["id"]: (r["customer_email"] or "").strip().lower() for r in rows}
    return ticket_id in emails and other_id in emails and emails[ticket_id] == emails[other_id] != ""


def customer_history(ticket_id: int) -> str:
    """Lists the customer's other tickets, newest first, as wrapped data: id, date, status, category, subject, summary.
    The ticket being drafted is left out."""
    rows = db.query(
        f"SELECT TOP ({MAX_HISTORY}) t.id, t.created_at, t.status, t.category, t.priority, t.subject, t.summary, "
        "(SELECT COUNT(*) FROM replies r WHERE r.ticket_id=t.id AND r.status='sent') AS sent "
        "FROM tickets t WHERE t.id<>? AND LOWER(t.customer_email)=(SELECT LOWER(customer_email) FROM tickets WHERE id=?) "
        "ORDER BY t.created_at DESC, t.id DESC", (ticket_id, ticket_id))
    return untrusted.wrap_history([{
        "id": r["id"], "date": str(r["created_at"])[:10], "status": r["status"], "category": r["category"] or "",
        "priority": r["priority"] or "", "subject": redaction.redact_pii(r["subject"]),
        "summary": redaction.redact_pii(r["summary"] or ""), "reply_sent": "yes" if r["sent"] else "no",
    } for r in rows])


def past_ticket(ticket_id: int) -> str:
    """Returns one ticket in full (subject, body and the replies that were actually sent) as wrapped data.
    Drafts that were never sent or were rejected are left out: the customer never saw them."""
    t = db.query("SELECT id, created_at, status, category, priority, subject, body FROM tickets WHERE id=?", (ticket_id,))[0]
    sent = db.query("SELECT draft FROM replies WHERE ticket_id=? AND status='sent' ORDER BY id", (ticket_id,))
    meta = {"id": t["id"], "date": str(t["created_at"])[:10], "status": t["status"], "category": t["category"] or "",
            "priority": t["priority"] or ""}
    return untrusted.wrap_past_ticket(meta, redaction.redact_pii(t["subject"]), redaction.redact_pii(t["body"]),
                                      [redaction.redact_pii(r["draft"]) for r in sent])


def references(text: str) -> list[str]:
    """Finds order, invoice and other reference numbers in already-masked text, in order of appearance, without repeats.
    They go to Claude next to each earlier ticket so a follow-up about the same order can be matched."""
    found = list(dict.fromkeys(m.group(0).strip() for m in _REFERENCE.finditer(text or "")))
    return found[:MAX_REFERENCES]


def analysis_history(ticket_id: int) -> tuple[str, list[int]]:
    """Returns the customer's last earlier tickets as wrapped data for the analysis prompt, and their ids.
    Adds who resolved each one and the reference numbers in its subject and text; the email is never returned."""
    rows = db.query(
        f"SELECT TOP ({MAX_HISTORY}) t.id, t.created_at, t.status, t.category, t.priority, t.subject, t.body, t.summary, u.username AS resolver, "
        "(SELECT COUNT(*) FROM replies r WHERE r.ticket_id=t.id AND r.status='sent') AS sent "
        "FROM tickets t LEFT JOIN users u ON u.id = t.assigned_to AND t.status = 'resolved' "
        "WHERE t.id<>? AND LOWER(t.customer_email)=(SELECT LOWER(customer_email) FROM tickets WHERE id=?) "
        "ORDER BY t.created_at DESC, t.id DESC", (ticket_id, ticket_id))
    items = []
    for r in rows:
        subject, body = redaction.redact_pii(r["subject"]), redaction.redact_pii(r["body"])
        items.append({
            "id": r["id"], "date": str(r["created_at"])[:10], "status": r["status"], "category": r["category"] or "",
            "priority": r["priority"] or "", "subject": subject, "summary": redaction.redact_pii(r["summary"] or ""),
            "reply_sent": "yes" if r["sent"] else "no", "resolved_by": r["resolver"] or "",
            "references": ", ".join(references(f"{subject}\n{r['summary'] or ''}\n{body}")),
        })
    return untrusted.wrap_history(items), [i["id"] for i in items]
