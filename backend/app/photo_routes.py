"""Photo damage check routes: a customer sends a photo in the live chat, fetches their own photos, and staff view photos and record a decision.

With the lead's Photo damage check switch (or live chat) off, the chat photo route answers 404 and nothing is saved or paid for.
The decision routes only record who confirmed or overrode an AI assessment; they never refund, replace or move money."""
import json
import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from usage_tracking import usage_context

from . import auth, config, cost_cap, db, live_chat, photo_check, photo_store, team

log = logging.getLogger("opspilot")
router = APIRouter(prefix="/api", tags=["photo-check"])
CUSTOMER = Depends(auth.require_customer)
OPS = Depends(auth.require_ops)
NEEDS_TICK = "Please tick \"Let our AI look at this photo\" to send it."
PREFIX = "photo: "   # marks a photo reply's team-only outcome, so it never counts toward the day's chat answers


class DecisionIn(BaseModel):
    """An optional note with a confirm or override decision."""
    note: str = ""


def _require_on() -> None:
    """Answers 404 unless live chat and the Photo damage check switch are both on, so a switched-off feature looks like it does not exist."""
    live_chat._require_on()
    if not photo_check.enabled():
        raise HTTPException(404, "Not found")


def _stopped(gate: str, why: str) -> dict:
    """Builds the result for a photo that gets no AI look (daily limit or cost cap): the plain hand-over wording, the reason for the team only."""
    return {"kind": "handoff", "body": photo_check.handoff_text(), "outcome": f"{gate}: {why}", "assessment_id": None, "detail": {"gate": gate}}


@router.post("/portal/chat/photo")
async def chat_photo(file: UploadFile = File(...), message: str = Form(""), session_id: int | None = Form(None), allow_ai: bool = Form(False), user: dict = CUSTOMER):
    """Takes one customer photo (with an optional message) through the gates: switch, chat state, the file check, the tick, one request at a time.
    Then the AI looks at it (3 a day), or the plain hand-over is shown; the customer sees a reply built in code and never a reason."""
    _require_on()
    if session_id is not None and live_chat._own_session(user, session_id)["status"] not in live_chat.OPEN_STATUSES:
        raise HTTPException(409, live_chat.ENDED)
    text = message.strip()
    if len(text) > config.LIVE_CHAT_MAX_MESSAGE:
        raise HTTPException(400, f"Please keep your message to {config.LIVE_CHAT_MAX_MESSAGE} characters or fewer.")
    try:
        data, media = photo_store.clean(await file.read(config.PHOTO_MAX_BYTES + 1))
    except photo_store.PhotoError as e:
        raise HTTPException(e.status, str(e)) from e
    sid = live_chat._resolve(user, session_id)
    if not (allow_ai or db.query("SELECT photo_consent FROM chat_sessions WHERE id=?", (sid,))[0]["photo_consent"]):
        raise HTTPException(422, NEEDS_TICK)
    if not live_chat._claim(sid):
        raise HTTPException(409, live_chat.BUSY)
    try:
        if allow_ai:
            db.execute("UPDATE chat_sessions SET photo_consent=1 WHERE id=?", (sid,))
        pid = photo_store.save(user["id"], data, media, session_id=sid)
        saved = [live_chat._store(sid, "customer", text, photo_id=pid)]
        if photo_check.checks_today(user["id"]) >= config.PHOTO_DAILY_CAP:
            result = _stopped("daily_cap", "The customer reached today's limit of photo checks")
        elif cost_cap.reached():
            result = _stopped("cost_cap", "The daily automatic cost cap is reached")
        else:
            with usage_context.bound(chat_session_id=sid):
                result = photo_check.run(user["id"], pid, data, media, text, session_id=sid)
        answered = result["kind"] in ("answer", "retry")
        saved.append(live_chat._store(sid, "ai" if answered else "system", result["body"], PREFIX + result["outcome"]))
        if result["kind"] == "answer":
            db.execute("UPDATE chat_sessions SET status='answered' WHERE id=?", (sid,))
        db.audit(user["username"], "photo_check", json.dumps({"session_id": sid, "assessment_id": result["assessment_id"], **result["detail"]}), outcome=result["outcome"])
    finally:
        live_chat._release(sid)
    return {"session_id": sid, "answered": answered, "offer_handoff": result["kind"] in ("answer", "handoff"), "label": "Answered by our AI assistant" if answered else None,
            "photo_consent": True, "messages": saved}


@router.get("/portal/photos/{pid}")
def my_photo(pid: int, user: dict = CUSTOMER):
    """Serves one of the customer's own photos; anyone else's (or a missing one) is the same 404."""
    photo = photo_store.row(pid)
    if not photo or photo["customer_user_id"] != user["id"]:
        raise HTTPException(404, "Not found")
    return photo_store.response(photo)


@router.get("/photos/{pid}")
def staff_photo(pid: int, user: dict = OPS):
    """Serves a photo to staff, only when it is attached to a ticket (a chat photo with no ticket stays private to its customer)."""
    photo = photo_store.row(pid)
    if not photo or photo["ticket_id"] is None:
        raise HTTPException(404, "Not found")
    return photo_store.response(photo)


def _decide(aid: int, status: str, body: DecisionIn, user: dict) -> dict:
    """Records a confirm or override of one assessment as the signed-in user (assignee or lead only), audited; changes nothing else."""
    rows = db.query("SELECT a.id, p.ticket_id FROM photo_assessments a JOIN damage_photos p ON p.id=a.photo_id WHERE a.id=?", (aid,))
    if not rows:
        raise HTTPException(404, "assessment not found")
    tid = rows[0]["ticket_id"]
    if tid is None:
        raise HTTPException(409, "This photo is not on a ticket yet.")
    ticket = db.query("SELECT assigned_to FROM tickets WHERE id=?", (tid,))
    if not ticket or not team.may_decide(user, ticket[0]):
        team.deny(user, f"photo_assessment_{status}", tid, "Only the assignee or the ops lead can confirm or override this assessment.")
    note = body.note.strip()[:500] or None
    db.execute("UPDATE photo_assessments SET status=?, decided_by=?, decided_at=SYSUTCDATETIME(), decision_note=? WHERE id=?", (status, user["username"], note, aid))
    db.audit(user["username"], f"photo_assessment_{status}", f"ticket={tid} assessment={aid}", ticket_id=tid,
             outcome=f"The AI photo assessment was {status} by a person" + (f": {note}" if note else "") + ". This records a decision only; nothing was refunded or replaced.")
    return next(a for a in photo_check.for_ticket(tid) if a["id"] == aid)


@router.post("/photo-assessments/{aid}/confirm")
def confirm(aid: int, body: DecisionIn, user: dict = OPS):
    """Confirms an AI photo assessment (assignee or ops lead); records a decision only."""
    return _decide(aid, "confirmed", body, user)


@router.post("/photo-assessments/{aid}/override")
def override(aid: int, body: DecisionIn, user: dict = OPS):
    """Overrides an AI photo assessment (assignee or ops lead); records a decision only."""
    return _decide(aid, "overridden", body, user)
