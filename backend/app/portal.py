"""Customer portal (BR-22): a signed-in customer reads and raises their own tickets, and nothing else.

Every response here is built from named columns, never SELECT *, so internal fields (category, priority, summary, assignee,
reasons, drafts, reviewer names, raw status) cannot reach a customer by accident. Another customer's id is a plain 404.
"""
import json
import re
from datetime import UTC, datetime, timedelta

import pyodbc
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from security import redaction

from . import (
    address_actions,
    assignment,
    attachments,
    auth,
    config,
    db,
    invoice_actions,
    lifecycle,
    lumo,
    photo_check,
    photo_store,
    plan_actions,
    reopen_flow,
    warranty_reply,
)
from .config import COOKIE_SECURE

DAILY_LIMIT = 10          # tickets a customer may raise per UTC day
MAX_SUBJECT = 120
MIN_BODY, MAX_BODY = 10, 4000
STAGES = ("Received", "With our team", "Replied", "Solved")
CATEGORY_CHOICES = ("Getting started", "Using Lumo AI", "Orders & shipping", "Billing & plans", "Account & privacy")   # the Lumo form's options
TEAMS = {"billing": "Billing team", "account": "Account team", "shipping": "Shipping team", "technical": "Technical team"}

CUSTOMER = Depends(auth.require_customer)
router = APIRouter(prefix="/api/portal", tags=["portal"])
ops_router = APIRouter(prefix="/api/customers", tags=["portal"], dependencies=[Depends(auth.require_ops)])

_TICKET = ("SELECT t.id, t.subject, t.category, t.created_at, t.assigned_at, t.resolved_at, t.status AS raw_status, t.resolved_by, t.waiting_since, t.reopen_note, t.is_english, t.auto_reply_state, "
           f"{lifecycle.CLOSE_SECONDS_SQL}, "
           "(SELECT MAX(r.decided_at) FROM replies r WHERE r.ticket_id = t.id AND r.status = 'sent') AS replied_at FROM tickets t ")


SIGNUP_MIN_PASSWORD = 8
SIGNUP_WINDOW_MINUTES = 10   # the sign-up limit is counted per address in windows of this length (the count comes from config.SIGNUP_RATE_LIMIT_PER_HOUR)
SIGNUP_REFUSED = "We couldn't create that account. Try a different username or email, or sign in."
_USERNAME = re.compile(r"^[a-z0-9][a-z0-9._-]{2,31}$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class SignupIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=200)
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=auth.MAX_PASSWORD)


def team_label(category: str | None) -> str:
    """Maps the category to the coarse team name a customer may see; 'Support team' before analysis and for other."""
    return TEAMS.get(category or "", "Support team")


def _iso(value) -> str | None:
    """Writes a database time (UTC, no zone) as an ISO string ending in Z."""
    return value.isoformat() + "Z" if value else None


def _stage(row: dict) -> int:
    """Derives 1 Received, 2 With our team, 3 Replied (waiting for the customer) or 4 Solved or Closed. Only these coarse steps
    leave the server: drafts, holds and the real status stay hidden."""
    if row["raw_status"] == "resolved":
        return 4
    if row["raw_status"] == "waiting_customer":
        return 3
    return 2 if row["assigned_at"] else 1


def _label(row: dict) -> str:
    """The customer's status word: Received, With our team, Replied: waiting for you, Solved (they or we confirmed) or Closed (no reply in time)."""
    if row["raw_status"] == "waiting_customer":
        return "Replied: waiting for you"
    if row["raw_status"] == "resolved":
        return "Closed" if row["resolved_by"] == "auto_close" else "Solved"
    return "With our team" if row["assigned_at"] else "Received"


def _can_reopen(row: dict) -> bool:
    """True while the ticket waits for the customer, or for REOPEN_DAYS after it was resolved."""
    if row["raw_status"] == "waiting_customer":
        return True
    return bool(row["raw_status"] == "resolved" and row["resolved_at"]
                and row["resolved_at"] >= datetime.now(UTC).replace(tzinfo=None) - timedelta(days=config.REOPEN_DAYS))


def _summary(row: dict) -> dict:
    """The list shape: id, subject, stage, the status word, team label, whether a reply was sent, can_confirm and times; nothing internal."""
    stage = _stage(row)
    times = [row["created_at"], row["assigned_at"], row["replied_at"], row["resolved_at"]]
    return {"id": row["id"], "subject": row["subject"], "stage": stage, "status": _label(row), "team": team_label(row["category"]),
            "can_confirm": row["raw_status"] == "waiting_customer",
            "has_reply": row["replied_at"] is not None, "created_at": _iso(row["created_at"]), "updated_at": _iso(max(t for t in times if t))}


def _detail(ticket_id: int, user_id: int) -> dict:
    """The ticket page shape for its owner: the list fields plus message, timeline, sent replies, their own reopen note and file names. 404 for anyone else."""
    rows = db.query(_TICKET.replace("t.subject,", "t.subject, t.body,") + "WHERE t.id = ? AND t.customer_user_id = ?", (ticket_id, user_id))
    if not rows:
        raise HTTPException(404, "ticket not found")
    row = rows[0]
    replies = db.query("SELECT draft, decided_at, source, fixed FROM replies WHERE ticket_id = ? AND status = 'sent' ORDER BY id", (ticket_id,))
    files = db.query("SELECT id, filename, kind, size_bytes FROM ticket_attachments WHERE ticket_id = ? ORDER BY id", (ticket_id,))
    at = [row["created_at"], row["assigned_at"], row["replied_at"], row["resolved_at"]]
    return {**_summary(row), "body": row["body"],
            "timeline": [{"label": label, "at": _iso(when)} for label, when in zip(STAGES, at, strict=True)],
            # only replies with status 'sent' are ever shown; by_ai marks one the AI sent by itself (never an edited, person-approved one)
            # ai_note: show "Answered instantly by our AI assistant" (AI-written replies only, never a fixed reply; SHOW_AI_REPLY_NOTE can turn it off)
            "replies": [{"text": r["draft"], "sent_at": _iso(r["decided_at"]), "by_ai": r["source"] == "ai" and not r["fixed"],
                         "ai_note": bool(config.SHOW_AI_REPLY_NOTE and r["source"] == "ai" and not r["fixed"])} for r in replies],
            "can_reopen": _can_reopen(row),
            # shown while a person is going to reply (another language, or the automatic reply was ruled out), so the customer is never left wondering
            "pending_message": "Thanks, our team will reply." if row["raw_status"] not in ("waiting_customer", "resolved") and not replies
            and (row["is_english"] is False or row["auto_reply_state"] == "blocked") else None,
            # every "still need help" note the customer wrote, oldest first, so the thread can show them in order
            "notes": [{"text": n["note"], "at": _iso(n["created_at"])} for n in db.query("SELECT note, created_at FROM ticket_notes WHERE ticket_id = ? ORDER BY id", (ticket_id,))],
            "plan_card": plan_actions.card_for_ticket(ticket_id, user_id),
            "address_card": address_actions.card_for_ticket(ticket_id, user_id),
            "invoice_card": invoice_actions.card_for_ticket(ticket_id, user_id),
            # seconds until a waiting ticket closes by itself, and how long a closed one waited (both null otherwise)
            "closes_in_seconds": row["auto_close_seconds_left"],
            "closed_after_seconds": int((row["resolved_at"] - row["waiting_since"]).total_seconds())
            if row["resolved_by"] == "auto_close" and row["resolved_at"] and row["waiting_since"] else None,
            "attachments": files}


def signup_tries() -> int:
    """Returns how many sign-up attempts one address may make in a window: the hourly setting split into 10-minute windows, rounded up (30 an hour is 5)."""
    return max(1, -(-config.SIGNUP_RATE_LIMIT_PER_HOUR * SIGNUP_WINDOW_MINUTES // 60))


def _signup_throttled(key: str) -> bool:
    """Records this sign-up attempt for the caller and says whether it already made too many in the window.
    Counted in login_attempts under a key no username can have (it contains a colon)."""
    used = db.query("SELECT COUNT(*) AS n FROM login_attempts WHERE username = ? AND created_at > DATEADD(MINUTE, ?, SYSUTCDATETIME())",
                    (key, -SIGNUP_WINDOW_MINUTES))[0]["n"]
    db.execute("INSERT login_attempts (username, succeeded) VALUES (?, 0)", (key,))
    return used >= signup_tries()


@router.post("/signup", status_code=201)
def signup(body: SignupIn, request: Request, response: Response):
    """Creates a customer account (never an ops role) and signs it in. For the demo there is no email check, see docs/decisions.md.
    A taken username or email gets one generic message, so the form cannot be used to find out who has an account."""
    host = request.client.host if request.client else "unknown"
    if _signup_throttled(f"signup:{host}"[:64]):
        raise HTTPException(429, "Too many sign-up attempts. Please try again in a few minutes.", headers={"Retry-After": str(SIGNUP_WINDOW_MINUTES * 60)})
    name, email, username = body.name.strip(), body.email.strip().lower(), body.username.strip().lower()
    if not name:
        raise HTTPException(422, "Enter your name.")
    if not _EMAIL.match(email):
        raise HTTPException(422, "Enter a valid email address.")
    if not _USERNAME.match(username):
        raise HTTPException(422, "Choose a username of 3 to 32 letters, numbers, dots, dashes or underscores.")
    if len(body.password) < SIGNUP_MIN_PASSWORD:
        raise HTTPException(422, f"Choose a password of at least {SIGNUP_MIN_PASSWORD} characters.")
    hashed = auth.hash_password(body.password)  # always hashed, so a taken name costs the same time as a free one
    if db.query("SELECT 1 AS x FROM users WHERE username = ? OR LOWER(email) = ?", (username, email)):
        raise HTTPException(409, SIGNUP_REFUSED)
    try:
        uid = db.execute("INSERT users (username, display_name, password_hash, role, email) VALUES (?,?,?, 'customer', ?)",
                         (username, name, hashed, email))
    except pyodbc.IntegrityError as e:  # two sign-ups with the same name at once: the unique index decides
        raise HTTPException(409, SIGNUP_REFUSED) from e
    token = auth.create_session(uid)
    response.set_cookie(auth.COOKIE, token, httponly=True, samesite="lax", secure=COOKIE_SECURE, path="/")
    db.audit(username, "customer_signup", f"user={uid}")
    if config.ENV == "development":   # sample order, plan and invoices so a fresh demo account has something to act on
        lumo.create_sample_data(uid)
    return {"id": uid, "username": username, "display_name": name, "role": "customer"}


@router.get("/tickets")
def my_tickets(user: dict = CUSTOMER):
    """Lists the signed-in customer's own tickets, newest first, in the portal's list shape."""
    rows = db.query(_TICKET + "WHERE t.customer_user_id = ? ORDER BY t.created_at DESC, t.id DESC", (user["id"],))
    return [_summary(r) for r in rows]


@router.get("/tickets/{tid}")
def my_ticket(tid: int, user: dict = CUSTOMER):
    """Returns one of the customer's own tickets with its timeline and sent replies; another customer's id is a 404."""
    return _detail(tid, user["id"])


@router.get("/orders")
def my_orders(user: dict = CUSTOMER):
    """Lists the signed-in customer's own orders (safe fields only: no address, price or customer id), newest first, each with whether its address can be changed and, once delivered, when its warranty ends."""
    return warranty_reply.order_extras(address_actions.order_extras(user["id"], lumo.list_orders(user["id"])))


@router.get("/account")
def my_account(user: dict = CUSTOMER):
    """Returns the customer's AI Pro plan (or null), their invoices, whether the plan can be changed now and the change still undoable."""
    return {"plan": lumo.get_plan(user["id"]), "invoices": lumo.list_invoices(user["id"]), **plan_actions.account_extras(user["id"]), **invoice_actions.account_extras(user["id"])}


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


class ReopenIn(BaseModel):
    """What the customer says is still not working (optional, up to 500 characters)."""
    note: str | None = Field(default=None, max_length=500)


@router.post("/tickets/{tid}/confirm")
def confirm(tid: int, user: dict = CUSTOMER):
    """The customer says the reply solved their problem: the ticket becomes resolved (by the customer). Only the owner,
    and only while it waits for them; audited with the customer's name."""
    if not db.query("SELECT 1 AS x FROM tickets WHERE id = ? AND customer_user_id = ?", (tid, user["id"])):
        raise HTTPException(404, "ticket not found")
    done = db.query("UPDATE tickets SET status='resolved', resolved_at=SYSUTCDATETIME(), resolved_by='customer' OUTPUT inserted.id AS id "
                    "WHERE id = ? AND customer_user_id = ? AND status='waiting_customer'", (tid, user["id"]))
    if not done:
        raise HTTPException(409, "This ticket isn't waiting for your answer.")
    db.audit(user["username"], "ticket_confirmed", f"ticket={tid}", ticket_id=tid, outcome="The customer confirmed the problem is solved")
    return _detail(tid, user["id"])


@router.post("/tickets/{tid}/reopen")
def reopen(tid: int, background: BackgroundTasks, body: ReopenIn | None = None, user: dict = CUSTOMER):
    """Reopens the customer's own ticket ("No, I still need help"): back to the team, same assignee or Needs a lead. Allowed while the
    ticket waits for them or for REOPEN_DAYS after it was resolved. The optional note is stored for ops (masked before any AI sees it).
    Audited with the note's length, never its text.
    Once per reopen, in the background: re-analysis, then one AI follow-up (first reopen only) or a pending draft a person approves (see reopen_flow)."""
    if not db.query("SELECT 1 AS x FROM tickets WHERE id = ? AND customer_user_id = ?", (tid, user["id"])):
        raise HTTPException(404, "ticket not found")
    note = ((body.note if body else None) or "").strip() or None
    moved = db.query("UPDATE tickets SET status='triaged', resolved_at=NULL, resolved_by=NULL, waiting_since=NULL, auto_reply_state='reopened', "
                     "auto_reply_at=SYSUTCDATETIME(), reopen_note=?, reopened_at=SYSUTCDATETIME(), auto_draft_state=NULL, auto_draft_reason=NULL, auto_draft_reply_id=NULL OUTPUT inserted.assigned_to AS assigned_to "
                     "WHERE id = ? AND customer_user_id = ? AND (status='waiting_customer' OR (status='resolved' "
                     "AND resolved_at >= DATEADD(DAY, ?, SYSUTCDATETIME())))", (note, tid, user["id"], -int(config.REOPEN_DAYS)))
    if not moved:
        raise HTTPException(409, "This ticket can't be reopened.")
    if moved[0]["assigned_to"] is None:
        assignment.mark_needs_lead(tid, "customer asked for more help", "portal")
    first = db.query("SELECT COUNT(*) AS n FROM audit_log WHERE ticket_id=? AND action='ticket_reopened'", (tid,))[0]["n"] == 0
    if note:
        db.execute("INSERT ticket_notes (ticket_id, note) VALUES (?, ?)", (tid, note))
    db.audit(user["username"], "ticket_reopened", f"ticket={tid} note_chars={len(note or '')}", ticket_id=tid,
             outcome="The customer said they still need help" + (" and left a note" if note else ""))
    if config.AUTO_TRIAGE and config.HAS_API_KEY:   # the same gate as the automatic analysis: no key or automatic AI off means no call
        background.add_task(reopen_flow.run, tid, first)
    return _detail(tid, user["id"])


@router.get("/limit")
def my_limit(user: dict = CUSTOMER):
    """Returns how many tickets the customer may still raise today (UTC day) and when the count resets."""
    used = db.query("SELECT COUNT(*) AS n FROM tickets WHERE customer_user_id = ? AND created_via = 'portal' "
                    "AND created_at >= CAST(CAST(SYSUTCDATETIME() AS DATE) AS DATETIME2)", (user["id"],))[0]["n"]
    return {"limit": DAILY_LIMIT, "remaining": max(0, DAILY_LIMIT - used), "resets_at": _resets_at()}


def _insert_if_under_limit(user: dict, email: str, subject: str, body: str, category_hint: str | None = None, blocked_reason: str | None = None) -> int | None:
    """Counts today's portal tickets and inserts the new one in one transaction that locks the customer's row, so parallel
    requests cannot pass the limit. Returns the new id, or None when the limit is reached (nothing is saved).
    `blocked_reason` creates the ticket already closed to auto-reply with that reason (a live chat hand-over: a person answers)."""
    c = db.conn()
    try:
        cur = c.cursor()
        cur.execute("SELECT id FROM dbo.users WITH (UPDLOCK, HOLDLOCK) WHERE id = ?", (user["id"],)).fetchone()
        used = cur.execute("SELECT COUNT(*) FROM dbo.tickets WHERE customer_user_id = ? AND created_via = 'portal' "
                           "AND created_at >= CAST(CAST(SYSUTCDATETIME() AS DATE) AS DATETIME2)", (user["id"],)).fetchone()[0]
        if used >= DAILY_LIMIT:
            c.rollback()
            return None
        if blocked_reason:
            tid = cur.execute("INSERT dbo.tickets (customer_email, subject, body, customer_user_id, created_via, category_hint, auto_reply_state, auto_reply_reason, "
                              "auto_reply_checks, auto_reply_at) OUTPUT INSERTED.id VALUES (?,?,?,?, 'portal', ?, 'blocked', ?, ?, SYSUTCDATETIME())",
                              (email, subject, body, user["id"], category_hint, blocked_reason,
                               json.dumps([{"key": "live_chat", "passed": False, "text": blocked_reason}]))).fetchone()[0]
        else:
            tid = cur.execute("INSERT dbo.tickets (customer_email, subject, body, customer_user_id, created_via, category_hint) OUTPUT INSERTED.id "
                              "VALUES (?,?,?,?, 'portal', ?)", (email, subject, body, user["id"], category_hint)).fetchone()[0]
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
async def raise_ticket(background: BackgroundTasks, subject: str = Form(...), body: str = Form(...), allow_ai: bool = Form(False), category: str = Form(""),
                       files: list[UploadFile] = File(default=[]), photo: UploadFile | None = File(None), photo_allow_ai: bool = Form(False), user: dict = CUSTOMER):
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
    shot = None   # (cleaned bytes, media type) of the one damage photo, checked before anything is saved
    if photo is not None and photo.filename:
        if not photo_check.enabled():
            raise HTTPException(404, "Not found")
        if not photo_allow_ai:
            raise HTTPException(422, "Please tick \"Let our AI look at this photo\" to send it.")
        try:
            shot = photo_store.clean(await photo.read(config.PHOTO_MAX_BYTES + 1))
        except photo_store.PhotoError as e:
            raise HTTPException(e.status, str(e)) from e
    rows = db.query("SELECT email FROM users WHERE id = ?", (user["id"],))
    if not rows or not rows[0]["email"]:
        raise HTTPException(409, "Your account has no email address, so a ticket cannot be raised. Please contact support.")
    tid = _insert_if_under_limit(user, rows[0]["email"], subject, body, category.strip() if category.strip() in CATEGORY_CHOICES else None)
    if tid is None:
        return JSONResponse(status_code=429, content={
            "detail": f"You've reached today's limit of {DAILY_LIMIT} tickets. You can raise more after midnight UTC.", "resets_at": _resets_at()})
    for p in prepared:
        attachments.store(tid, p, allow_ai, user["username"])
    if shot:   # the photo task runs the normal analysis first, then the photo check (so it replaces the plain analysis task)
        background.add_task(photo_check.after_ticket, tid, user["id"], photo_store.save(user["id"], shot[0], shot[1], ticket_id=tid), shot[0], shot[1], f"{subject}\n{body}")
        return _detail(tid, user["id"])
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
