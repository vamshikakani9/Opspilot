"""Customer portal (BR-22): a signed-in customer reads and raises their own tickets, and nothing else.

Every response here is built from named columns, never SELECT *, so internal fields (category, priority, summary, assignee,
reasons, drafts, reviewer names, raw status) cannot reach a customer by accident. Another customer's id is a plain 404.
"""
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse

from security import redaction

from . import assignment, attachments, auth, db

DAILY_LIMIT = 10          # tickets a customer may raise per UTC day
MAX_SUBJECT = 120
MIN_BODY, MAX_BODY = 10, 4000
STAGES = ("Received", "With our team", "Replied", "Resolved")
TEAMS = {"billing": "Billing team", "account": "Account team", "shipping": "Shipping team", "technical": "Technical team"}

CUSTOMER = Depends(auth.require_customer)
router = APIRouter(prefix="/api/portal", tags=["portal"])
ops_router = APIRouter(prefix="/api/customers", tags=["portal"], dependencies=[Depends(auth.require_ops)])

_TICKET = ("SELECT t.id, t.subject, t.category, t.created_at, t.assigned_at, t.resolved_at, "
           "(SELECT MAX(r.decided_at) FROM replies r WHERE r.ticket_id = t.id AND r.status = 'sent') AS replied_at FROM tickets t ")


def team_label(category: str | None) -> str:
    """Maps the category to the coarse team name a customer may see; 'Support team' before analysis and for other."""
    return TEAMS.get(category or "", "Support team")


def _iso(value) -> str | None:
    """Writes a database time (UTC, no zone) as an ISO string ending in Z."""
    return value.isoformat() + "Z" if value else None


def _stage(row: dict) -> int:
    """Derives 1 Received, 2 With our team, 3 Replied or 4 Resolved from timestamps, so the raw status (which would reveal drafts) stays hidden."""
    if row["resolved_at"]:
        return 4
    if row["replied_at"]:
        return 3
    return 2 if row["assigned_at"] else 1


def _summary(row: dict) -> dict:
    """The list shape: id, subject, stage and its label, team label, whether a reply was sent, and times; nothing internal."""
    stage = _stage(row)
    times = [row["created_at"], row["assigned_at"], row["replied_at"], row["resolved_at"]]
    return {"id": row["id"], "subject": row["subject"], "stage": stage, "status": STAGES[stage - 1], "team": team_label(row["category"]),
            "has_reply": row["replied_at"] is not None, "created_at": _iso(row["created_at"]), "updated_at": _iso(max(t for t in times if t))}


def _detail(ticket_id: int, user_id: int) -> dict:
    """The ticket page shape for its owner: the list fields plus message, timeline, sent replies and file names. 404 for anyone else."""
    rows = db.query(_TICKET.replace("t.subject,", "t.subject, t.body, t.auto_reply_state, t.status AS raw_status,") + "WHERE t.id = ? AND t.customer_user_id = ?", (ticket_id, user_id))
    if not rows:
        raise HTTPException(404, "ticket not found")
    row = rows[0]
    replies = db.query("SELECT draft, decided_at, source FROM replies WHERE ticket_id = ? AND status = 'sent' ORDER BY id", (ticket_id,))
    files = db.query("SELECT id, filename, kind, size_bytes FROM ticket_attachments WHERE ticket_id = ? ORDER BY id", (ticket_id,))
    at = [row["created_at"], row["assigned_at"], row["replied_at"], row["resolved_at"]]
    return {**_summary(row), "body": row["body"],
            "timeline": [{"label": label, "at": _iso(when)} for label, when in zip(STAGES, at, strict=True)],
            # only replies with status 'sent' are ever shown; by_ai marks one the AI sent by itself (never an edited, person-approved one)
            "replies": [{"text": r["draft"], "sent_at": _iso(r["decided_at"]), "by_ai": r["source"] == "ai"} for r in replies],
            "can_reopen": row["raw_status"] == "resolved" and row["auto_reply_state"] == "sent",
            "attachments": files}


@router.get("/tickets")
def my_tickets(user: dict = CUSTOMER):
    """Lists the signed-in customer's own tickets, newest first, in the portal's list shape."""
    rows = db.query(_TICKET + "WHERE t.customer_user_id = ? ORDER BY t.created_at DESC, t.id DESC", (user["id"],))
    return [_summary(r) for r in rows]


@router.get("/tickets/{tid}")
def my_ticket(tid: int, user: dict = CUSTOMER):
    """Returns one of the customer's own tickets with its timeline and sent replies; another customer's id is a 404."""
    return _detail(tid, user["id"])


@router.get("/attachments/{aid}")
def my_attachment(aid: int, user: dict = CUSTOMER):
    """Returns a file attached to one of the customer's own tickets; anyone else's file is a 404."""
    rows = db.query("SELECT a.id, a.filename, a.kind, a.media_type, a.data FROM ticket_attachments a "
                    "JOIN tickets t ON t.id = a.ticket_id WHERE a.id = ? AND t.customer_user_id = ?", (aid, user["id"]))
    if not rows:
        raise HTTPException(404, "attachment not found")
    return attachments.file_response(rows[0])


def _resets_at() -> str:
    """Returns the next 00:00 UTC as an ISO string, when the daily ticket count starts again."""
    now = datetime.now(UTC)
    return (now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)).isoformat().replace("+00:00", "Z")


@router.post("/tickets/{tid}/reopen")
def reopen(tid: int, user: dict = CUSTOMER):
    """Reopens the customer's own ticket after an AI reply ("Still need help?"): back to the team, same assignee or Needs a lead.
    Only a ticket the AI answered can be reopened this way, once; it is never auto-replied again. Audited with the customer's name."""
    if not db.query("SELECT 1 AS x FROM tickets WHERE id = ? AND customer_user_id = ?", (tid, user["id"])):
        raise HTTPException(404, "ticket not found")
    moved = db.query("UPDATE tickets SET status='triaged', resolved_at=NULL, auto_reply_state='reopened', auto_reply_at=SYSUTCDATETIME() "
                     "OUTPUT inserted.assigned_to AS assigned_to WHERE id = ? AND customer_user_id = ? AND status='resolved' AND auto_reply_state='sent'",
                     (tid, user["id"]))
    if not moved:
        raise HTTPException(409, "This ticket can't be reopened.")
    if moved[0]["assigned_to"] is None:
        assignment.mark_needs_lead(tid, "customer asked for more help after an AI reply", "portal")
    db.audit(user["username"], "ticket_reopened", f"ticket={tid}", ticket_id=tid, outcome="The customer asked for more help after the AI reply")
    return _detail(tid, user["id"])


@router.get("/limit")
def my_limit(user: dict = CUSTOMER):
    """Returns how many tickets the customer may still raise today (UTC day) and when the count resets."""
    used = db.query("SELECT COUNT(*) AS n FROM tickets WHERE customer_user_id = ? AND created_via = 'portal' "
                    "AND created_at >= CAST(CAST(SYSUTCDATETIME() AS DATE) AS DATETIME2)", (user["id"],))[0]["n"]
    return {"limit": DAILY_LIMIT, "remaining": max(0, DAILY_LIMIT - used), "resets_at": _resets_at()}


def _insert_if_under_limit(user: dict, email: str, subject: str, body: str) -> int | None:
    """Counts today's portal tickets and inserts the new one in one transaction that locks the customer's row, so parallel
    requests cannot pass the limit. Returns the new id, or None when the limit is reached (nothing is saved)."""
    c = db.conn()
    try:
        cur = c.cursor()
        cur.execute("SELECT id FROM dbo.users WITH (UPDLOCK, HOLDLOCK) WHERE id = ?", (user["id"],)).fetchone()
        used = cur.execute("SELECT COUNT(*) FROM dbo.tickets WHERE customer_user_id = ? AND created_via = 'portal' "
                           "AND created_at >= CAST(CAST(SYSUTCDATETIME() AS DATE) AS DATETIME2)", (user["id"],)).fetchone()[0]
        if used >= DAILY_LIMIT:
            c.rollback()
            return None
        tid = cur.execute("INSERT dbo.tickets (customer_email, subject, body, customer_user_id, created_via) OUTPUT INSERTED.id "
                          "VALUES (?,?,?,?, 'portal')", (email, subject, body, user["id"])).fetchone()[0]
        cur.execute("INSERT dbo.audit_log (actor, action, detail, ticket_id) VALUES (?,?,?,?)",
                    (user["username"], "ticket_created", redaction.redact(f"ticket={tid} via=portal"), tid))
        c.commit()
        return tid
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


@router.post("/tickets", status_code=201)
async def raise_ticket(background: BackgroundTasks, subject: str = Form(...), body: str = Form(...), allow_ai: bool = Form(False),
                       files: list[UploadFile] = File(default=[]), user: dict = CUSTOMER):
    """Raises a ticket for the signed-in customer: their own email, up to 5 files (read by Claude only if they ticked the box),
    at most 10 a day. Everything is checked before anything is saved; then the automatic analysis and assignment are queued."""
    subject, body = subject.strip(), body.strip()
    if not subject or len(subject) > MAX_SUBJECT:
        raise HTTPException(422, f"Add a short subject (up to {MAX_SUBJECT} characters) so we can find your ticket later.")
    if len(body) < MIN_BODY or len(body) > MAX_BODY:
        raise HTTPException(422, f"Tell us a little more (between {MIN_BODY} and {MAX_BODY:,} characters).")
    sent = [f for f in files if f.filename]
    if len(sent) > attachments.MAX_FILES:
        raise HTTPException(422, f"You can attach at most {attachments.MAX_FILES} files.")
    prepared = []
    for f in sent:
        try:
            prepared.append(attachments.prepare(f.filename or "", await f.read(attachments.MAX_PDF_BYTES + 1)))
        except attachments.AttachmentError as e:
            raise HTTPException(e.status, str(e)) from e
    rows = db.query("SELECT email FROM users WHERE id = ?", (user["id"],))
    if not rows or not rows[0]["email"]:
        raise HTTPException(409, "Your account has no email address, so a ticket cannot be raised. Please contact support.")
    tid = _insert_if_under_limit(user, rows[0]["email"], subject, body)
    if tid is None:
        return JSONResponse(status_code=429, content={
            "detail": f"You've reached today's limit of {DAILY_LIMIT} tickets. You can raise more after midnight UTC.", "resets_at": _resets_at()})
    for p in prepared:
        attachments.store(tid, p, allow_ai, user["username"])
    from . import main  # late import: main includes this router, and its tests patch AUTO_TRIAGE and _auto_triage
    if main.AUTO_TRIAGE:
        background.add_task(main._auto_triage, tid)
    return _detail(tid, user["id"])


def resolve_customer(email: str | None, customer_user_id: int | None) -> tuple[str, int | None]:
    """For a ticket an ops user creates: returns (email, customer account id or None).
    A chosen account supplies its own email; a typed email that exactly matches an active customer account is linked too."""
    if customer_user_id is not None:
        rows = db.query("SELECT id, email FROM users WHERE id = ? AND role = 'customer' AND is_active = 1", (customer_user_id,))
        if not rows or not rows[0]["email"]:
            raise HTTPException(422, "That is not an active customer account with an email address.")
        return rows[0]["email"], rows[0]["id"]
    if not email:
        raise HTTPException(422, "Choose a customer account or enter the customer's email.")
    rows = db.query("SELECT id FROM users WHERE role = 'customer' AND is_active = 1 AND email = ?", (email.strip(),))
    return email.strip(), rows[0]["id"] if rows else None


@ops_router.get("")
def customer_accounts():
    """Lists the active customer accounts (id, display name, email) for the ops New ticket form."""
    return db.query("SELECT id, display_name, email FROM users WHERE role = 'customer' AND is_active = 1 AND email IS NOT NULL "
                    "ORDER BY display_name")
