"""Live chat on the Lumo website: the lead's switch, the public config, the gates every customer message passes, and the stored chat.

It is a plug-in. With the switch off the chat routes answer 404, no row is written and nothing costs anything.
After the gates the message goes to chat_pipeline (the AI answer, or a fixed hand-over message). Customers only ever see
the public message shape and fixed, plain wording; why a message was stopped or handed over, a held draft and the sources are
kept in chat_messages (outcome, held_draft, sources) and the audit log for the team and are never returned by the customer API."""
import json
import logging
import threading

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from usage_tracking import usage_context

from . import action_settings, auth, chat_pipeline, config, cost_cap, db, photo_store, portal

log = logging.getLogger("opspilot")
router = APIRouter(prefix="/api", tags=["live-chat"])
CUSTOMER = Depends(auth.require_customer)
LEAD_USER = Depends(auth.require_lead)
SETTING_KEY = "live_chat_enabled"
# One fixed message for every reason the AI does not answer (limit, cost cap, a failed check): the real reason is never shown to the customer.
CANNOT_ANSWER = chat_pipeline.HANDOFF
ENDED = "This chat has ended. Please start a new chat."
BUSY = "Please wait for the answer to your last message."
OPEN_STATUSES = ("open", "answered")
HANDOFF_REASON = "Came from live chat: a person answers"   # shown to the team on the ticket; the AI never answers it a second time
CREATED = "Ticket #{id} created – our team will reply by email and in your tickets."   # shown in the chat after the one-click button
SHORT_BODY_NOTE = "Came from live chat — the full conversation is in the Live chat panel."
_registry = threading.Lock()
_busy: set[int] = set()    # sessions with a message in progress; one process serves the app, so memory is enough


class SettingIn(BaseModel):
    """The live chat switch."""
    enabled: bool


class MessageIn(BaseModel):
    """One customer message, for the current chat unless a session id is given."""
    message: str
    session_id: int | None = None


# ------------------------------------------------------------------ the switch
def enabled() -> bool:
    """Reads the lead's live chat switch live (off unless the row says 1; a missing row counts as off)."""
    rows = db.query("SELECT setting_value FROM app_settings WHERE setting_key=?", (SETTING_KEY,))
    return bool(rows) and rows[0]["setting_value"].strip() == "1"


def _view() -> dict:
    """The live chat switch as the Settings page shows it."""
    return {"enabled": enabled()}


@router.get("/settings/live-chat")
def get_setting(user: dict = LEAD_USER):
    """Shows the live chat switch (ops lead only)."""
    return _view()


@router.put("/settings/live-chat")
def put_setting(body: SettingIn, user: dict = LEAD_USER):
    """Turns live chat on or off as the signed-in lead, audited with the old and new value; it applies from the next message."""
    before = enabled()
    if before != body.enabled:
        value = "1" if body.enabled else "0"
        if db.query("SELECT 1 AS x FROM app_settings WHERE setting_key=?", (SETTING_KEY,)):
            db.execute("UPDATE app_settings SET setting_value=?, updated_by=?, updated_at=SYSUTCDATETIME() WHERE setting_key=?",
                       (value, user["username"], SETTING_KEY))
        else:
            db.execute("INSERT app_settings (setting_key, setting_value, updated_by) VALUES (?, ?, ?)", (SETTING_KEY, value, user["username"]))
        db.audit(user["username"], "settings_changed", f"{SETTING_KEY}: {'on' if before else 'off'} -> {'on' if body.enabled else 'off'}",
                 outcome=f"Live chat on Lumo switched {'on' if body.enabled else 'off'}")
    return _view()


@router.get("/portal/chat/config")
def chat_config():
    """Tells the website whether to show the chat bubble, and (only when the lead switched it on) whether photo checks are on; it needs no sign-in and returns nothing else."""
    return {"enabled": enabled(), **({"photo_check": True} if action_settings.is_enabled("photo_check") else {})}


def _require_on() -> None:
    """Answers 404 when live chat is off, so a switched-off chat looks like it does not exist."""
    if not enabled():
        raise HTTPException(404, "Not found")


# ------------------------------------------------------------------ sessions and messages
def _public(row: dict) -> dict:
    """Returns the only fields of a message a customer may see (never outcome, held draft or sources); photo_id appears only on a message that carried a photo."""
    out = {"id": row["id"], "role": row["role"], "body": row["body"], "created_at": row["created_at"].isoformat() + "Z"}
    if row.get("photo_id"):
        out["photo_id"] = row["photo_id"]
    return out


def _messages(sid: int) -> list[dict]:
    """Lists a session's messages oldest first, in the public shape."""
    return [_public(r) for r in db.query("SELECT id, role, body, created_at, photo_id FROM chat_messages WHERE session_id=? ORDER BY id", (sid,))]


def _own_session(user: dict, sid: int) -> dict:
    """Returns the customer's own session, or 404 (the same answer for another customer's session and for one that does not exist)."""
    rows = db.query("SELECT id, status, ticket_id FROM chat_sessions WHERE id=? AND customer_user_id=?", (sid, user["id"]))
    if not rows:
        raise HTTPException(404, "Not found")
    return rows[0]


def _resolve(user: dict, sid: int | None) -> int:
    """Returns the session to use: the given one, else the customer's latest open chat, else a new one (audited).
    A lock makes two messages sent at once share one new session."""
    if sid is not None:
        return sid
    with _registry:
        rows = db.query("SELECT TOP 1 id FROM chat_sessions WHERE customer_user_id=? AND status IN ('open','answered') ORDER BY last_at DESC, id DESC", (user["id"],))
        if rows:
            return rows[0]["id"]
        new_id = db.execute("INSERT chat_sessions (customer_user_id) VALUES (?)", (user["id"],))
    db.audit(user["username"], "live_chat_started", f"session={new_id}", outcome="A customer started a live chat")
    return new_id


def _store(sid: int, role: str, body: str, outcome: str | None = None, held_draft: str | None = None, sources: list | None = None, photo_id: int | None = None) -> dict:
    """Saves one message, keeping the team-only outcome, held draft and sources apart from what the customer sees; bumps the session's last activity."""
    mid = db.execute("INSERT chat_messages (session_id, role, body, outcome, held_draft, sources, photo_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
                     (sid, role, body, (outcome or "")[:400] or None, held_draft, json.dumps(sources) if sources is not None else None, photo_id))
    db.execute("UPDATE chat_sessions SET last_at=SYSUTCDATETIME() WHERE id=?", (sid,))
    return _public(db.query("SELECT id, role, body, created_at, photo_id FROM chat_messages WHERE id=?", (mid,))[0])


def _answers_today(customer_id: int) -> int:
    """Counts the AI answers this customer got today (UTC), across all their chats; photo check replies have their own limit and are not counted."""
    return db.query("SELECT COUNT(*) AS n FROM chat_messages m JOIN chat_sessions s ON s.id = m.session_id "
                    "WHERE s.customer_user_id=? AND m.role='ai' AND ISNULL(m.outcome, '') NOT LIKE 'photo:%' AND m.created_at >= CAST(CAST(SYSUTCDATETIME() AS DATE) AS DATETIME2)",
                    (customer_id,))[0]["n"]


def _claim(sid: int) -> bool:
    """Marks a session as busy; returns False when a message of it is already being handled."""
    with _registry:
        if sid in _busy:
            return False
        _busy.add(sid)
        return True


def _release(sid: int) -> None:
    """Marks a session as free again."""
    with _registry:
        _busy.discard(sid)


def _turns(sid: int) -> list[dict]:
    """Returns the last turns of a chat, oldest first: each customer message with the AI answer that followed it, if any."""
    rows = db.query("SELECT TOP 12 role, body FROM chat_messages WHERE session_id=? AND role IN ('customer', 'ai') ORDER BY id DESC", (sid,))[::-1]
    turns: list[dict] = []
    for r in rows:
        if r["role"] == "customer":
            turns.append({"customer": r["body"], "ai": None})
        elif turns and turns[-1]["ai"] is None:
            turns[-1]["ai"] = r["body"]
    return turns[-chat_pipeline.MAX_TURNS:]


def _usable(text: str) -> bool:
    """Tells whether a message is worth keeping: not empty and within the length limit."""
    return 0 < len(text) <= config.LIVE_CHAT_MAX_MESSAGE


def _stopped(user: dict, sid: int | None, text: str, gate: str, why: str) -> dict:
    """Ends a message at a gate with one fixed customer message and the offer to create a ticket.
    The customer's question is kept for the team; the real reason goes to the team-only outcome and the audit log."""
    sid = _resolve(user, sid)
    saved = [_store(sid, "customer", text)] if _usable(text) else []
    saved.append(_store(sid, "system", CANNOT_ANSWER, outcome=f"{gate}: {why}"))
    db.audit(user["username"], "live_chat_blocked", f"session={sid} gate={gate}", outcome=why)
    return {"session_id": sid, "answered": False, "offer_handoff": True, "label": None, "messages": saved}


@router.get("/portal/chat/session")
def current_session(user: dict = CUSTOMER):
    """Returns the customer's latest open chat with its messages, or none (so the bubble can reopen where they left off)."""
    _require_on()
    rows = db.query("SELECT TOP 1 id, photo_consent FROM chat_sessions WHERE customer_user_id=? AND status IN ('open','answered') ORDER BY last_at DESC, id DESC", (user["id"],))
    if not rows:
        return {"session_id": None, "messages": []}
    return {"session_id": rows[0]["id"], "messages": _messages(rows[0]["id"]), **({"photo_consent": True} if rows[0]["photo_consent"] else {})}


@router.get("/portal/chat/sessions/{sid}")
def one_session(sid: int, user: dict = CUSTOMER):
    """Returns one of the customer's own chats with its messages; anyone else's is a 404."""
    _require_on()
    _own_session(user, sid)
    consent = db.query("SELECT photo_consent FROM chat_sessions WHERE id=?", (sid,))[0]["photo_consent"]
    return {"session_id": sid, "messages": _messages(sid), **({"photo_consent": True} if consent else {})}


@router.post("/portal/chat/messages")
def post_message(body: MessageIn, user: dict = CUSTOMER):
    """Takes one customer message through the gates in order: daily answer limit, shared cost cap, length, one request at a time.
    Then the pipeline answers it (labelled as the AI's), points to the Account page, or hands over; a stopped message gets one plain message."""
    _require_on()
    if body.session_id is not None and _own_session(user, body.session_id)["status"] not in OPEN_STATUSES:
        raise HTTPException(409, ENDED)
    text = body.message.strip()
    used = _answers_today(user["id"])
    if used >= config.LIVE_CHAT_DAILY_CAP:
        return _stopped(user, body.session_id, text, "daily_cap", "The customer reached today's limit of chat answers")
    if cost_cap.reached():
        return _stopped(user, body.session_id, text, "cost_cap", "The daily automatic cost cap is reached")
    if not text:
        raise HTTPException(400, "Please type a message.")
    if len(text) > config.LIVE_CHAT_MAX_MESSAGE:
        raise HTTPException(400, f"Please keep your message to {config.LIVE_CHAT_MAX_MESSAGE} characters or fewer.")
    sid = _resolve(user, body.session_id)
    if not _claim(sid):
        raise HTTPException(409, BUSY)
    try:
        turns = _turns(sid)
        saved = [_store(sid, "customer", text)]
        with usage_context.bound(chat_session_id=sid):
            result = chat_pipeline.answer(user, text, turns, used)
        answered = result["kind"] == "answer"
        saved.append(_store(sid, "ai" if answered else "system", result["body"], result["outcome"], result["held_draft"], result["sources"]))
        if answered:
            db.execute("UPDATE chat_sessions SET status='answered' WHERE id=?", (sid,))
        db.audit(user["username"], f"live_chat_{result['kind']}", json.dumps({"session_id": sid, **result["detail"]}), outcome=result["outcome"])
    finally:
        _release(sid)
    return {"session_id": sid, "answered": answered, "offer_handoff": result["kind"] == "handoff", "label": chat_pipeline.AI_LABEL if answered else None, "messages": saved}


# ------------------------------------------------------------------ "Create a ticket" (one click, one ticket per chat)
def for_ticket(tid: int) -> dict | None:
    """Returns the chat linked to a ticket for the ops page (every message with its team-only outcome), or None when the ticket did not come from a chat."""
    rows = db.query("SELECT id, last_at FROM chat_sessions WHERE ticket_id=?", (tid,))
    if not rows:
        return None
    handed = db.query("SELECT TOP 1 created_at FROM audit_log WHERE ticket_id=? AND action='live_chat_handed_off' ORDER BY id", (tid,))
    msgs = db.query("SELECT id, role, body, created_at, outcome FROM chat_messages WHERE session_id=? ORDER BY id", (rows[0]["id"],))
    return {"session_id": rows[0]["id"], "handed_off_at": handed[0]["created_at"] if handed else rows[0]["last_at"], "messages": msgs}


def _subject(latest: str) -> str:
    """Makes the ticket subject from the customer's latest message: one line, trimmed to the subject limit."""
    one = " ".join(latest.split())
    return one if len(one) <= portal.MAX_SUBJECT else one[:portal.MAX_SUBJECT - 3].rstrip() + "..."


def _handed(tid: int) -> dict:
    """Builds the customer's answer to a hand-over: the ticket number, what happens next and where to find it; nothing internal."""
    return {"ticket_id": tid, "message": CREATED.format(id=tid), "my_tickets_path": "/tickets", "ticket_path": f"/tickets/{tid}"}


@usage_context.for_ticket("tid")
def _after_handoff(tid: int, reply_id: int | None) -> None:
    """Runs the normal automatic analysis and assignment for the new ticket, then makes the held chat reply (if there is one) the draft.
    The held reply is already a pending reply, so no second draft is written; the ticket then shows as drafted for the assignee or the lead."""
    from . import main  # late import: main includes this router, and its tests patch _auto_triage
    main._auto_triage(tid)
    if reply_id and db.query("UPDATE tickets SET status='drafted', auto_draft_state='drafted', auto_draft_reason=NULL, auto_draft_reply_id=?, "
                             "auto_draft_at=SYSUTCDATETIME() OUTPUT inserted.id AS id WHERE id=? AND status='triaged'", (reply_id, tid)):
        db.audit("live_chat", "live_chat_draft_attached", f"ticket={tid} reply={reply_id}", ticket_id=tid,
                 outcome="The reply the AI wrote in the chat (held by the reviewer) is the draft, waiting for approval by the assignee or the ops lead")


@router.post("/portal/chat/sessions/{sid}/handoff")
def handoff(sid: int, background: BackgroundTasks, user: dict = CUSTOMER):
    """Turns the customer's own chat into one normal ticket (subject and short body from the latest customer message; the AI gets the whole chat as context), through the daily ticket limit.
    The ticket starts closed to auto-reply; a reviewer-held chat reply becomes its draft. Calling it again returns the same ticket."""
    _require_on()
    s = _own_session(user, sid)
    if s["ticket_id"]:
        return _handed(s["ticket_id"])
    if s["status"] == "closed":
        raise HTTPException(409, ENDED)
    latest = db.query("SELECT TOP 1 body FROM chat_messages WHERE session_id=? AND role='customer' ORDER BY id DESC", (sid,))
    if not latest:
        raise HTTPException(409, "Please send a message first.")
    if not _claim(sid):
        raise HTTPException(409, BUSY)
    try:
        if _own_session(user, sid)["ticket_id"]:   # a parallel call got there first
            return _handed(_own_session(user, sid)["ticket_id"])
        rows = db.query("SELECT email FROM users WHERE id=?", (user["id"],))
        if not rows or not rows[0]["email"]:
            raise HTTPException(409, "Your account has no email address, so a ticket cannot be raised. Please contact support.")
        tid = portal._insert_if_under_limit(user, rows[0]["email"], _subject(latest[0]["body"]), f"{latest[0]['body']}\n\n{SHORT_BODY_NOTE}", blocked_reason=HANDOFF_REASON)
        if tid is None:
            return JSONResponse(status_code=429, content={
                "detail": f"You've reached today's limit of {portal.DAILY_LIMIT} tickets. You can raise more after midnight UTC.", "resets_at": portal._resets_at()})
        held = db.query("SELECT TOP 1 held_draft, sources FROM chat_messages WHERE session_id=? AND held_draft IS NOT NULL ORDER BY id DESC", (sid,))
        reply_id = None
        if held:
            ids = [x["id"] for x in json.loads(held[0]["sources"] or "[]") if x.get("id") is not None]
            reply_id = db.execute("INSERT replies (ticket_id, draft, sources, ai_original_draft) VALUES (?,?,?,?)", (tid, held[0]["held_draft"], json.dumps(ids), held[0]["held_draft"]))
        db.execute("UPDATE chat_sessions SET ticket_id=?, status='handed_off', last_at=SYSUTCDATETIME() WHERE id=?", (tid, sid))
        linked = photo_store.link_session_to_ticket(sid, tid)   # the chat's photos and their AI assessments now belong to the ticket
        db.audit(user["username"], "live_chat_handed_off", json.dumps({"session_id": sid, "ticket_id": tid, "held_reply": reply_id, "photos": linked}), ticket_id=tid,
                 outcome="The customer pressed Create a ticket in the chat; the chat is the ticket text" + (" and the AI's held reply is the draft" if reply_id else ""))
    finally:
        _release(sid)
    from . import main  # late import: main includes this router, and its tests patch AUTO_TRIAGE
    if main.AUTO_TRIAGE:
        background.add_task(_after_handoff, tid, reply_id)
    return _handed(tid)
