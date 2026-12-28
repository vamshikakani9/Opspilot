# Route groups and the rule file to read before changing them (the rules load only for files they list):
# tickets, triage, replies, approve/reject/regenerate, outbox -> .claude/rules/feature-tickets.md
# attachments (and defer_triage) -> .claude/rules/feature-attachments.md
# documents, upload, ask-docs -> .claude/rules/feature-documents.md
# analytics/ask -> .claude/rules/feature-analytics.md
import json
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime

import anthropic
import pyodbc
from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from llm.errors import AIError, translate
from security import untrusted
from usage_tracking.usage_dashboard import router as usage_router

from . import (
    action_settings,
    address_actions,
    agent,
    ai_health,
    analytics,
    analytics_overview,
    ask_docs,
    assignment,
    attachments,
    auth,
    auto_draft,
    auto_reply,
    auto_send,
    batch,
    billing_info,
    config,
    cost_cap,
    db,
    extract,
    graceful,
    invoice_actions,
    lifecycle,
    live_chat,
    outbox,
    password_reset,
    photo_check,
    photo_routes,
    plan_actions,
    portal,
    reopen_flow,
    reply_checks,
    reviewer_agent,
    team,
)
from .config import AUTO_TRIAGE, HAS_API_KEY, MODEL

log = logging.getLogger("opspilot")


@asynccontextmanager
async def _lifespan(_: FastAPI):
    """Refuses to start if automatic analysis could run on an unpriced model, restarts any unfinished batch triage and
    closes any auto-reply decision the last run left half-made, then starts the sender of held AI replies."""
    cost_cap.check_startup(MODEL, AUTO_TRIAGE, HAS_API_KEY)
    batch.resume()
    auto_reply.recover_interrupted()
    auto_send.recover_sending()
    auto_send.start_poller()
    yield
    auto_send.stop_poller()


app = FastAPI(title="OpsPilot", lifespan=_lifespan)


# ---- error handling: every Claude / database failure becomes a clear JSON error, never a bare 500 ----
@app.exception_handler(AIError)
async def _ai_error(_: Request, e: AIError):
    return JSONResponse({"detail": e.detail}, status_code=e.status_code)


@app.exception_handler(anthropic.AnthropicError)
async def _anthropic_error(_: Request, e: anthropic.AnthropicError):
    err = translate(e)
    log.warning("Claude API error: %s: %s", type(e).__name__, e)
    return JSONResponse({"detail": err.detail}, status_code=err.status_code)


@app.exception_handler(TypeError)
async def _type_error(_: Request, e: TypeError):
    err = translate(e)  # the SDK raises TypeError when no credential is configured
    if err.status_code == 500:
        log.exception("unhandled TypeError")
        return JSONResponse({"detail": "Internal server error"}, status_code=500)
    return JSONResponse({"detail": err.detail}, status_code=err.status_code)


@app.exception_handler(pyodbc.Error)
async def _db_error(_: Request, e: pyodbc.Error):
    log.error("database error: %s", e)
    return JSONResponse({"detail": "The database is unavailable. Is SQL Server running?"}, status_code=503)


@app.get("/api/health")
def health():
    try:
        db.query("SELECT 1 AS ok")
        database = True
    except Exception:
        database = False
    return {"database": database, "anthropic_key": HAS_API_KEY, "model": MODEL, "auto_triage": AUTO_TRIAGE,
            "outbound_transport": os.getenv("OUTBOUND_TRANSPORT", "mock")}

app.include_router(auth.router)
app.include_router(billing_info.router)   # the lead's switch for AI answers to general billing and account questions
app.include_router(analytics_overview.router)   # the Analytics "At a glance" numbers (read-only, lead only)
app.include_router(portal.router)
app.include_router(invoice_actions.router)  # BR-27 A5: resend an invoice copy (customers only)
app.include_router(address_actions.router)  # BR-27 A4: change the delivery address (customers only)
app.include_router(plan_actions.router)  # BR-27 A3: pause or cancel AI Pro (customers only)      # the customer portal: customers only, its own response shapes
app.include_router(portal.ops_router)  # customer accounts for the ops New ticket form
app.include_router(team.router)         # team load and reassigning tickets
app.include_router(auto_draft.router)   # BR-24 2b: the lead's auto-draft switch
app.include_router(live_chat.router)   # live chat on Lumo: the lead's switch, the public config and the customer chat routes
app.include_router(photo_routes.router)
app.include_router(ai_health.router)   # AI Health page: read-only team-level numbers for ops users   # photo damage check: customer chat photo, photo files, staff confirm or override
app.include_router(reviewer_agent.router)   # the lead's AI reviewer switch
app.include_router(reopen_flow.router)   # the lead's AI follow-up switch
app.include_router(password_reset.router)  # BR-27 A2: Forgot password and Reset password (public, customers only)
app.include_router(action_settings.router)  # BR-27: the lead's per-action switches
app.include_router(auto_send.router)    # BR-24: cancel or edit a held AI reply, and the lead's auto-reply switch
app.include_router(usage_router, dependencies=[Depends(auth.require_lead)])  # usage and cost: ops lead only
app.middleware("http")(auth.origin_guard)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", *config.WEBSITE_ORIGINS],
                   allow_methods=["*"], allow_headers=["*"])

OPS_USER = Depends(auth.require_ops)    # specialists and the ops lead; as a parameter it also gives the signed-in user
LEAD_USER = Depends(auth.require_lead)  # the ops lead only
OPS, LEAD = [OPS_USER], [LEAD_USER]     # for routes that need the check but not the user
EMAIL = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
STATUSES = {"new", "triaged", "drafted", "waiting_customer", "resolved"}
# "drafted" is set by writing a draft, never by hand, so a ticket cannot claim a draft that does not exist.
MANUAL_STATUSES = {"new", "triaged", "resolved"}


class TicketIn(BaseModel):
    customer_email: str | None = Field(default=None, pattern=EMAIL, max_length=200)  # not needed when customer_user_id is given
    customer_user_id: int | None = None
    subject: str = Field(min_length=1, max_length=300)
    body: str = Field(min_length=1, max_length=10000)


class TicketUpdate(BaseModel):
    subject: str | None = Field(default=None, max_length=300)
    body: str | None = Field(default=None, max_length=10000)
    status: str | None = None
    category: str | None = None
    priority: str | None = None


class ReplyIn(BaseModel):
    draft: str = Field(min_length=1, max_length=10000)
    source_doc_ids: list[int] = Field(default_factory=list, max_length=20)


class DocumentIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    content: str = Field(min_length=1, max_length=100000)


class Decision(BaseModel):
    edited_draft: str | None = Field(default=None, max_length=10000)


class Question(BaseModel):
    question: str


class DocQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


# ---------------------------------------------------------------- tickets
@app.get("/api/tickets", dependencies=OPS)
def list_tickets(status: str | None = None, q: str | None = None):
    if status and status not in STATUSES:
        raise HTTPException(422, f"status must be one of {sorted(STATUSES)}")
    sql, params = (f"SELECT t.*, u.display_name AS assignee_name, u.username AS assignee_username, {auto_send.SECONDS_LEFT_SQL}, {lifecycle.CLOSE_SECONDS_SQL} FROM tickets t "
                   "LEFT JOIN users u ON u.id = t.assigned_to WHERE 1=1"), []
    if status:
        sql += " AND t.status=?"
        params.append(status)
    if q and q.strip():
        sql += " AND (t.subject LIKE ? OR t.body LIKE ? OR t.customer_email LIKE ?)"
        params += [f"%{q.strip()}%"] * 3
    # Newest first, sorted here: an ORDER BY over these wide rows (long text columns) makes SQL Server Express queue for a big memory grant, which took seconds.
    rows = db.query(sql, tuple(params))
    rows.sort(key=lambda r: (r["created_at"] or datetime.min, r["id"]), reverse=True)
    return rows


def _auto_triage(tid: int) -> None:
    """Analyses and assigns a freshly created ticket after the response has been sent. Never raises: a Claude or
    database problem must not affect the ticket, so it is written to the audit log (shown in the ticket's steps), the
    ticket goes to Needs a lead and stays 'new' for a person to analyse by hand. With no API key, or once the daily
    automatic cost cap is reached, Claude is not called at all."""
    try:
        rows = db.query("SELECT status FROM tickets WHERE id=?", (tid,))
        if not rows or rows[0]["status"] != "new":  # someone may have triaged it by hand already
            return
        if not HAS_API_KEY:
            assignment.mark_needs_lead(tid, "AI analysis not configured", "agent")
        elif cost_cap.reached():
            assignment.mark_needs_lead(tid, "daily automatic analysis cost cap reached", "agent")
        else:
            agent.triage(tid, task="auto_triage")
            graceful.consider(tid)    # off-topic and test messages get a fixed reply, rude ones go to a person (code only, no AI call)
            auto_reply.consider(tid)  # BR-24: decides once and never raises
            auto_send.hold(tid)       # an eligible ticket's reply is held; only auto_send can send it, after the hold
            auto_draft.consider(tid)  # BR-24 2b: a pending draft for a ticket a person must answer; decides once, never raises
    except Exception as e:  # noqa: BLE001
        reason = translate(e).detail
        log.warning("auto-triage of ticket %s failed: %s: %s", tid, type(e).__name__, e)
        try:
            db.audit("agent", "auto_triage_failed", f"ticket={tid} {type(e).__name__}", ticket_id=tid, outcome=reason)
            assignment.mark_needs_lead(tid, f"analysis failed: {reason}"[:300], "agent")
        except Exception:  # noqa: BLE001
            pass  # the database itself is down: nothing more to record


@app.post("/api/tickets", status_code=201)
def create_ticket(t: TicketIn, background: BackgroundTasks, defer_triage: bool = False, user: dict = OPS_USER):
    """Creates a ticket for a customer account or a typed email and, unless defer_triage is set, queues its automatic triage.
    The page defers when files are being attached, so Claude sees them, and then calls /auto-triage."""
    email, owner = portal.resolve_customer(t.customer_email, t.customer_user_id)
    tid = db.execute("INSERT tickets (customer_email, subject, body, customer_user_id, created_via) VALUES (?,?,?,?, 'ops')",
                     (email, t.subject.strip(), t.body.strip(), owner))
    db.audit(user["username"], "ticket_created", f"ticket={tid}", ticket_id=tid)
    if AUTO_TRIAGE and not defer_triage:
        background.add_task(_auto_triage, tid)
    return db.query("SELECT * FROM tickets WHERE id=?", (tid,))[0]


@app.post("/api/tickets/{tid}/auto-triage", status_code=202, dependencies=OPS)
def start_auto_triage(tid: int, background: BackgroundTasks):
    """Queues the automatic triage of a ticket created with defer_triage (a no-op when AUTO_TRIAGE is off)."""
    if not db.query("SELECT 1 AS x FROM tickets WHERE id=?", (tid,)):
        raise HTTPException(404, "ticket not found")
    if AUTO_TRIAGE:
        background.add_task(_auto_triage, tid)
    return {"queued": bool(AUTO_TRIAGE)}


# ---------------------------------------------------------- attachments (BR-17)
@app.post("/api/tickets/{tid}/attachments", status_code=201)
async def add_attachment(tid: int, file: UploadFile = File(...), allow_ai: bool = Form(False), user: dict = OPS_USER):
    """Attaches a screenshot or PDF to a ticket. Claude reads it only if allow_ai is true (see attachments.py)."""
    if not db.query("SELECT 1 AS x FROM tickets WHERE id=?", (tid,)):
        raise HTTPException(404, "ticket not found")
    data = await file.read(attachments.MAX_PDF_BYTES + 1)
    try:
        return attachments.add(tid, file.filename or "", data, allow_ai, user["username"])
    except attachments.AttachmentError as e:
        raise HTTPException(e.status, str(e)) from e


@app.get("/api/attachments/{aid}", dependencies=OPS)
def download_attachment(aid: int):
    """Returns the file's bytes. Images show inline; a PDF is offered as a download. Served as the sniffed type with
    nosniff and a sandboxing policy, so a hostile file cannot run in the app's origin."""
    a = attachments.fetch(aid)
    if a is None:
        raise HTTPException(404, "attachment not found")
    return attachments.file_response(a)


@app.delete("/api/attachments/{aid}")
def delete_attachment(aid: int, user: dict = OPS_USER):
    """Removes an attachment (audited with the signed-in user)."""
    if attachments.remove(aid, user["username"]) is None:
        raise HTTPException(404, "attachment not found")
    return {"deleted": aid}


@app.get("/api/tickets/{tid}")
def get_ticket(tid: int, user: dict = OPS_USER):
    """Returns one ticket with its replies and files, its assignee's name, and whether this user may decide a draft or reassign it."""
    rows = db.query(f"SELECT t.*, u.display_name AS assignee_name, u.username AS assignee_username, {auto_send.SECONDS_LEFT_SQL}, {lifecycle.CLOSE_SECONDS_SQL} FROM tickets t "
                    "LEFT JOIN users u ON u.id = t.assigned_to WHERE t.id=?", (tid,))
    if not rows:
        raise HTTPException(404, "ticket not found")
    return {**rows[0], "can_decide": team.may_decide(user, rows[0]), "can_reassign": team.may_reassign(user, rows[0]), "replies": db.query("SELECT r.*, u.display_name AS reviewer_name FROM replies r LEFT JOIN users u ON u.username = r.reviewer WHERE r.ticket_id=? ORDER BY r.id DESC", (tid,)),
            "attachments": attachments.for_ticket(tid),
            "customer_actions": plan_actions.for_ops(tid),
            "live_chat": live_chat.for_ticket(tid),
            "photo_assessments": photo_check.for_ticket(tid),
            "notes": db.query("SELECT note AS text, created_at AS at FROM ticket_notes WHERE ticket_id=? ORDER BY id", (tid,)),
            # hints for the reviewer only: phrasing that looks like an attempt to instruct the AI
            "security_flags": untrusted.warnings(f"{rows[0]['subject']}\n{rows[0]['body']}")}


@app.patch("/api/tickets/{tid}")
def update_ticket(tid: int, u: TicketUpdate, user: dict = OPS_USER):
    """Lets an ops user correct a ticket: subject, body, status, and the AI's category or priority.
    The signed-in user is the audit actor; a status change is refused while a draft awaits approval."""
    rows = db.query("SELECT * FROM tickets WHERE id=?", (tid,))
    if not rows:
        raise HTTPException(404, "ticket not found")
    ticket, reviewer = rows[0], user["username"]
    props = agent.TRIAGE_TOOL["input_schema"]["properties"]
    wanted = {k: (v.strip() if k in ("subject", "body") else v) for k, v in u.model_dump().items() if v is not None}
    if not wanted:
        raise HTTPException(422, "nothing to change")
    for k in ("subject", "body"):
        if k in wanted and not wanted[k]:
            raise HTTPException(422, f"{k} cannot be empty")
    for k in ("category", "priority"):
        if k in wanted and wanted[k] not in props[k]["enum"]:
            raise HTTPException(422, f"{k} must be one of {props[k]['enum']}")
    changes = {k: v for k, v in wanted.items() if v != ticket[k]}
    if "status" in changes:
        if changes["status"] not in MANUAL_STATUSES:
            raise HTTPException(422, f"status must be one of {sorted(MANUAL_STATUSES)} (drafted is set by drafting a reply)")
        if db.query("SELECT 1 AS x FROM replies WHERE ticket_id=? AND status='pending'", (tid,)):
            raise HTTPException(409, "Approve or reject the pending draft before changing the status.")
        if db.query("SELECT 1 AS x FROM replies WHERE ticket_id=? AND status IN ('held','sending')", (tid,)):
            raise HTTPException(409, "An AI reply is waiting to be sent: cancel or edit it before changing the status.")
    if changes:
        sets = [f"{k}=?" for k in changes]
        if "status" in changes:
            sets.append("resolved_at=SYSUTCDATETIME(), resolved_by='person', waiting_since=NULL" if changes["status"] == "resolved"
                        else "resolved_at=NULL, resolved_by=NULL, waiting_since=NULL")
        db.execute(f"UPDATE tickets SET {', '.join(sets)} WHERE id=?", (*changes.values(), tid))
        # The text itself stays out of the audit log; it records which fields changed and the old and new short values.
        notes = [f"{k} changed" if k in ("subject", "body") else f"{k}: {ticket[k] or 'none'} → {v}" for k, v in changes.items()]
        db.audit(reviewer, "ticket_edited", f"ticket={tid} fields={','.join(changes)}", ticket_id=tid, outcome="; ".join(notes))
    return get_ticket(tid, user)


def _require_ticket(tid: int):
    if not db.query("SELECT 1 AS x FROM tickets WHERE id=?", (tid,)):
        raise HTTPException(404, "ticket not found")


@app.get("/api/tickets/{tid}/steps", dependencies=OPS)
def ticket_steps(tid: int):
    """What the AI and the reviewers did on this ticket, oldest first (the 'Agent steps' panel)."""
    _require_ticket(tid)
    return db.query(
        "SELECT id, actor, action, detail, outcome, created_at FROM audit_log "
        "WHERE ticket_id=? AND action<>'draft_reply' ORDER BY id", (tid,))


@app.get("/api/triage/backlog", dependencies=OPS)
def backlog_status():
    """Reports the progress of the current or last batch triage."""
    return batch.status()


@app.post("/api/triage/backlog", status_code=202, dependencies=LEAD)
def start_backlog(background: BackgroundTasks):
    """Submits every ticket still new (up to the per-run cap) as one Message Batches job and waits for it in the background.
    Billed at half price; results usually arrive within an hour. Only one job at a time."""
    try:
        state, job = batch.start()
    except batch.Busy as e:
        raise HTTPException(409, str(e)) from e
    if job:
        background.add_task(batch.run, job)
    return state


@app.post("/api/tickets/{tid}/triage", dependencies=OPS)
def triage(tid: int):
    _require_ticket(tid)
    return agent.triage(tid)


@app.post("/api/tickets/{tid}/replies", status_code=201)
def add_reply(tid: int, r: ReplyIn, user: dict = OPS_USER):
    """Saves text an ops user chose (such as an Ask Docs answer) as a pending draft on the ticket.
    It is not sent: like every draft it waits for approval. Refused if the ticket is resolved or already has a draft waiting."""
    rows = db.query("SELECT status FROM tickets WHERE id=?", (tid,))
    if not rows:
        raise HTTPException(404, "ticket not found")
    reviewer, draft = user["username"], r.draft.strip()
    if not draft:
        raise HTTPException(422, "draft cannot be empty")
    if rows[0]["status"] == "resolved":
        raise HTTPException(409, "This ticket is already resolved. Reopen it before adding a reply.")
    if db.query("SELECT 1 AS x FROM replies WHERE ticket_id=? AND status='pending'", (tid,)):
        raise HTTPException(409, "This ticket already has a draft waiting for approval. Edit or reject it first.")
    if db.query("SELECT 1 AS x FROM replies WHERE ticket_id=? AND status IN ('held','sending')", (tid,)):
        raise HTTPException(409, "An AI reply is waiting to be sent: cancel or edit it first.")
    ids = list(dict.fromkeys(r.source_doc_ids))
    found = {d["id"] for d in db.query(f"SELECT id FROM documents WHERE id IN ({','.join('?' * len(ids))})", tuple(ids))} if ids else set()
    known = [i for i in ids if i in found]  # keeps the order given and drops documents that no longer exist
    rid = db.execute("INSERT replies (ticket_id, draft, sources) VALUES (?,?,?)", (tid, draft, json.dumps(known)))
    db.execute("UPDATE tickets SET status='drafted' WHERE id=?", (tid,))
    db.audit(reviewer, "reply_from_docs", f"ticket={tid} reply={rid} docs={','.join(map(str, known))}", ticket_id=tid,
             outcome="Draft added from an Ask Docs answer; it still needs approval.")
    return {"reply_id": rid, "ticket_id": tid}


@app.post("/api/tickets/{tid}/draft", dependencies=OPS)
def draft(tid: int):
    _require_ticket(tid)
    return {"reply_id": agent.draft(tid)}


# ---------------------------------------------------------------- replies
def _decide(rid: int, status: str, d: Decision, user: dict, note: str = ""):
    """Approves or rejects a pending reply as the signed-in ops user, who must be the ticket's assignee or the ops lead;
    only approval delivers it. `note` is appended to the audit detail (used when a rejection is part of a regeneration)."""
    reviewer = user["username"]
    rows = db.query("SELECT * FROM replies WHERE id=?", (rid,))
    if not rows:
        raise HTTPException(404, "reply not found")
    reply = rows[0]
    team.require_decide(user, reply["ticket_id"], "approve" if status == "approved" else "reject")
    if reply["status"] != "pending":
        raise HTTPException(409, f"reply already {reply['status']}")

    if status == "approved":
        if reply_checks.signed_by_staff(d.edited_draft if d.edited_draft is not None else reply["draft"]):
            db.audit(reviewer, "reply_blocked", f"reply={rid}", ticket_id=reply["ticket_id"], outcome=reply_checks.STAFF_SIGNOFF)
            raise HTTPException(422, reply_checks.STAFF_SIGNOFF)
        if d.edited_draft is not None:
            reply["draft"] = d.edited_draft
            db.execute("UPDATE replies SET draft=? WHERE id=?", (d.edited_draft, rid))
        ticket = db.query("SELECT * FROM tickets WHERE id=?", (reply["ticket_id"],))[0]
        try:
            outbox.deliver(reply, ticket)  # the only place a reply leaves the system
        except RuntimeError as e:
            db.audit(reviewer, "reply_delivery_failed", f"reply={rid} {e}", ticket_id=reply["ticket_id"])
            raise HTTPException(502, str(e)) from e
        db.execute("UPDATE replies SET status='sent', reviewer=?, decided_at=SYSUTCDATETIME() WHERE id=?",
                   (reviewer, rid))
        lifecycle.mark_replied(reply["ticket_id"])  # a sent reply waits for the customer; it does not resolve the ticket
    else:
        db.execute("UPDATE replies SET status='rejected', reviewer=?, decided_at=SYSUTCDATETIME() WHERE id=?",
                   (reviewer, rid))
    db.audit(reviewer, f"reply_{status}", f"reply={rid}{note}", ticket_id=reply["ticket_id"])
    return {"reply_id": rid, "status": "sent" if status == "approved" else status}


@app.post("/api/replies/{rid}/approve")
def approve(rid: int, d: Decision, user: dict = OPS_USER):
    return _decide(rid, "approved", d, user)


@app.post("/api/replies/{rid}/reject")
def reject(rid: int, d: Decision, user: dict = OPS_USER):
    return _decide(rid, "rejected", d, user)


@app.post("/api/replies/{rid}/regenerate")
def regenerate(rid: int, d: Decision, user: dict = OPS_USER):
    """Rejects a pending draft and has Claude write a new one for the same ticket.
    The new draft is written first, so if Claude fails the current draft stays pending and untouched."""
    rows = db.query("SELECT ticket_id, status FROM replies WHERE id=?", (rid,))
    if not rows:
        raise HTTPException(404, "reply not found")
    team.require_decide(user, rows[0]["ticket_id"], "regenerate")   # before the paid call, not after it
    if rows[0]["status"] != "pending":
        raise HTTPException(409, f"reply already {rows[0]['status']}")
    new_id = agent.draft(rows[0]["ticket_id"])
    _decide(rid, "rejected", d, user, note=f" regenerated as reply={new_id}")
    return {"reply_id": new_id, "rejected_reply_id": rid}


# -------------------------------------------------------------- documents
@app.get("/api/documents", dependencies=OPS)
def list_documents():
    return db.query("SELECT id, title, content, created_at FROM documents ORDER BY created_at DESC, id DESC")


def _document_response(did: int, text: str) -> dict:
    """The stored document plus warnings if its text looks like instructions aimed at the AI (it will be read by it)."""
    flags = untrusted.scan(text)
    if flags:
        db.audit("api", "document_flagged", f"document={did} flags={','.join(flags)}")
    return {**db.query("SELECT id, title, content, created_at FROM documents WHERE id=?", (did,))[0],
            "security_flags": untrusted.warnings(text)}


@app.post("/api/documents", status_code=201)
def create_document(doc: DocumentIn, user: dict = LEAD_USER):
    did = db.execute("INSERT documents (title, content) VALUES (?,?)", (doc.title.strip(), doc.content.strip()))
    db.audit(user["username"], "document_created", f"document={did}")
    return _document_response(did, doc.content)


@app.post("/api/documents/upload", status_code=201)
async def upload_document(file: UploadFile = File(...), title: str = Form(""), user: dict = LEAD_USER):
    data = await file.read(extract.MAX_BYTES + 1)
    try:
        text = extract.extract_text(file.filename or "", data)
    except extract.ExtractError as e:
        raise HTTPException(422, str(e)) from e
    name = title.strip() or extract.default_title(file.filename or "")
    did = db.execute("INSERT documents (title, content) VALUES (?,?)", (name[:300], text))
    db.audit(user["username"], "document_uploaded", f"document={did} file={(file.filename or '')[:100]} chars={len(text)}")
    return _document_response(did, text)


@app.delete("/api/documents/{did}")
def delete_document(did: int, user: dict = LEAD_USER):
    if not db.query("SELECT 1 AS x FROM documents WHERE id=?", (did,)):
        raise HTTPException(404, "document not found")
    db.execute("DELETE FROM documents WHERE id=?", (did,))
    db.audit(user["username"], "document_deleted", f"document={did}")
    return {"deleted": did}


# ------------------------------------------------------ audit log / outbox
@app.get("/api/audit", dependencies=LEAD)
def list_audit(limit: int = Query(100, ge=1, le=500), actor: str | None = None, action: str | None = None):
    sql, params = "SELECT TOP (?) * FROM audit_log WHERE 1=1", [limit]
    if actor:
        sql += " AND actor=?"
        params.append(actor)
    if action:
        sql += " AND action LIKE ?"
        params.append(f"%{action}%")
    return db.query(sql + " ORDER BY id DESC", tuple(params))


@app.get("/api/outbox", dependencies=OPS)
def list_outbox(limit: int = Query(100, ge=1, le=500)):
    """Lists the delivered replies, newest first; notices that are not replies are on their own lead-only route."""
    return db.query("SELECT TOP (?) * FROM outbox WHERE kind = 'reply' ORDER BY id DESC", (limit,))


@app.get("/api/outbox/notices", dependencies=[Depends(auth.require_lead)])
def list_notices(limit: int = Query(100, ge=1, le=500)):
    """Lists the notices sent to customers that are not replies (such as password reset emails); the ops lead only."""
    return db.query("SELECT TOP (?) * FROM outbox WHERE kind <> 'reply' ORDER BY id DESC", (limit,))


# -------------------------------------------------------------- ask docs
@app.post("/api/ask-docs", dependencies=OPS)
def ask_documents(q: DocQuestion):
    """Streams an answer drawn only from the uploaded documents, as server-sent events (see ask_docs.ask)."""
    question = q.question.strip()
    if not question:
        raise HTTPException(422, "question cannot be empty")
    return StreamingResponse((ask_docs.sse(e) for e in ask_docs.ask(question)), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# -------------------------------------------------------------- analytics
@app.post("/api/analytics/ask", dependencies=LEAD)
async def ask(q: Question):
    answer, queries, table = await analytics.ask_detailed(q.question)
    return {"answer": answer, "queries": queries, "table": table}
