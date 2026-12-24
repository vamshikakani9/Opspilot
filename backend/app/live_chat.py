"""Live chat on the Lumo website: the lead's switch, the public config, and the gates every customer message passes.

It is a plug-in. With the switch off the chat routes answer 404, no row is written and nothing costs anything.
This is the skeleton: once the gates pass the customer gets a fixed placeholder; the AI pipeline comes later.
Customers only ever see the public message shape and fixed, plain wording; the reason a message was stopped is kept
in chat_messages.outcome for the team and is never returned by the customer API."""
import logging
import threading

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from . import auth, config, cost_cap, db

log = logging.getLogger("opspilot")
router = APIRouter(prefix="/api", tags=["live-chat"])
CUSTOMER = Depends(auth.require_customer)
LEAD_USER = Depends(auth.require_lead)
SETTING_KEY = "live_chat_enabled"
PLACEHOLDER = "Thanks — live chat answers are coming soon."
# One fixed message for every reason the AI cannot answer (limit, cost cap): the real reason is never shown to the customer.
CANNOT_ANSWER = "I can't answer that here right now. You can talk to our team instead."
ENDED = "This chat has ended. Please start a new chat."
BUSY = "Please wait for the answer to your last message."
OPEN_STATUSES = ("open", "answered")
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
    """Tells the website whether to show the chat bubble; this is the only thing it returns and it needs no sign-in."""
    return {"enabled": enabled()}


def _require_on() -> None:
    """Answers 404 when live chat is off, so a switched-off chat looks like it does not exist."""
    if not enabled():
        raise HTTPException(404, "Not found")


# ------------------------------------------------------------------ sessions and messages
def _public(row: dict) -> dict:
    """Returns the only fields of a message a customer may see (never outcome, held draft or sources)."""
    return {"id": row["id"], "role": row["role"], "body": row["body"], "created_at": row["created_at"].isoformat() + "Z"}


def _messages(sid: int) -> list[dict]:
    """Lists a session's messages oldest first, in the public shape."""
    return [_public(r) for r in db.query("SELECT id, role, body, created_at FROM chat_messages WHERE session_id=? ORDER BY id", (sid,))]


def _own_session(user: dict, sid: int) -> dict:
    """Returns the customer's own session, or 404 (the same answer for another customer's session and for one that does not exist)."""
    rows = db.query("SELECT id, status FROM chat_sessions WHERE id=? AND customer_user_id=?", (sid, user["id"]))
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


def _store(sid: int, role: str, body: str, outcome: str | None = None) -> dict:
    """Saves one message (the team-only outcome is kept apart from what the customer sees) and bumps the session's last activity."""
    mid = db.execute("INSERT chat_messages (session_id, role, body, outcome) VALUES (?, ?, ?, ?)", (sid, role, body, outcome))
    db.execute("UPDATE chat_sessions SET last_at=SYSUTCDATETIME() WHERE id=?", (sid,))
    return _public(db.query("SELECT id, role, body, created_at FROM chat_messages WHERE id=?", (mid,))[0])


def _answers_today(customer_id: int) -> int:
    """Counts the AI answers this customer got today (UTC), across all their chats."""
    return db.query("SELECT COUNT(*) AS n FROM chat_messages m JOIN chat_sessions s ON s.id = m.session_id "
                    "WHERE s.customer_user_id=? AND m.role='ai' AND m.created_at >= CAST(CAST(SYSUTCDATETIME() AS DATE) AS DATETIME2)",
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


def _usable(text: str) -> bool:
    """Tells whether a message is worth keeping: not empty and within the length limit."""
    return 0 < len(text) <= config.LIVE_CHAT_MAX_MESSAGE


def _stopped(user: dict, sid: int | None, text: str, gate: str, why: str) -> dict:
    """Ends a message at a gate with one fixed customer message and the offer to talk to the team.
    The customer's question is kept for the team; the real reason goes to the team-only outcome and the audit log."""
    sid = _resolve(user, sid)
    saved = [_store(sid, "customer", text)] if _usable(text) else []
    saved.append(_store(sid, "system", CANNOT_ANSWER, outcome=f"{gate}: {why}"))
    db.audit(user["username"], "live_chat_blocked", f"session={sid} gate={gate}", outcome=why)
    return {"session_id": sid, "answered": False, "offer_team": True, "messages": saved}


@router.get("/portal/chat/session")
def current_session(user: dict = CUSTOMER):
    """Returns the customer's latest open chat with its messages, or none (so the bubble can reopen where they left off)."""
    _require_on()
    rows = db.query("SELECT TOP 1 id FROM chat_sessions WHERE customer_user_id=? AND status IN ('open','answered') ORDER BY last_at DESC, id DESC", (user["id"],))
    return {"session_id": rows[0]["id"], "messages": _messages(rows[0]["id"])} if rows else {"session_id": None, "messages": []}


@router.get("/portal/chat/sessions/{sid}")
def one_session(sid: int, user: dict = CUSTOMER):
    """Returns one of the customer's own chats with its messages; anyone else's is a 404."""
    _require_on()
    _own_session(user, sid)
    return {"session_id": sid, "messages": _messages(sid)}


@router.post("/portal/chat/messages")
def post_message(body: MessageIn, user: dict = CUSTOMER):
    """Takes one customer message through the gates in order: daily answer limit, shared cost cap, length, one request at a time.
    After the gates the reply is a fixed placeholder; a stopped message gets one plain message and the offer to talk to the team."""
    _require_on()
    if body.session_id is not None and _own_session(user, body.session_id)["status"] not in OPEN_STATUSES:
        raise HTTPException(409, ENDED)
    text = body.message.strip()
    if _answers_today(user["id"]) >= config.LIVE_CHAT_DAILY_CAP:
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
        saved = [_store(sid, "customer", text), _store(sid, "system", PLACEHOLDER, outcome="placeholder: the live chat AI is not built yet")]
    finally:
        _release(sid)
    return {"session_id": sid, "answered": False, "offer_team": False, "messages": saved}
