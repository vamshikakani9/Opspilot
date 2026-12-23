"""BR-24: holds an eligible AI reply, sends it after the hold, and lets the assignee or lead cancel or edit it first.

This is the fixed, non-AI job that sends an AI reply; the AI module (auto_reply.py) has no way to reach the outbox.
The hold is the stored `send_after` time on the replies row, so a restart loses nothing. Every move out of 'held' is one
atomic UPDATE, so a reply is sent, cancelled or edited exactly once, and the outbox's unique reply id stops a double delivery.
Cancel, edit and the lead's switch are routes here; nothing else can send an AI reply."""
import json
import logging
import threading

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from . import auth, auto_reply, config, db, lifecycle, outbox, reply_checks, team

log = logging.getLogger("opspilot")
router = APIRouter(prefix="/api", tags=["auto-reply"])
OPS_USER = Depends(auth.require_ops)
LEAD_USER = Depends(auth.require_lead)
MAX_EDIT_CHARS = 5000
ACTOR = auto_reply.ACTOR
SECONDS_LEFT_SQL = ("(SELECT CASE WHEN DATEDIFF(SECOND, SYSUTCDATETIME(), MIN(r.send_after)) < 0 THEN 0 "
                    "ELSE DATEDIFF(SECOND, SYSUTCDATETIME(), MIN(r.send_after)) END FROM replies r "
                    "WHERE r.ticket_id = t.id AND r.status = 'held') AS auto_reply_seconds_left")
_stop = threading.Event()
_thread: threading.Thread | None = None


# ------------------------------------------------------------------ hold
def _signed(text: str) -> str:
    """Puts the team sign-off before the footer of a fixed reply (unless it already has it), so customers see "Lumo Support team" and never a person's name."""
    footer = config.AUTO_REPLY_FOOTER
    if reply_checks.TEAM_SIGNOFF in text:
        return text
    if text.rstrip().endswith(footer):
        return f"{text.rstrip()[:-len(footer)].rstrip()}\n\n{reply_checks.TEAM_SIGNOFF}\n\n{footer}"
    return f"{text.rstrip()}\n\n{reply_checks.TEAM_SIGNOFF}"


def hold(tid: int) -> int | None:
    """Turns an eligible ticket into a held reply (a replies row waiting until send_after) and returns its id, else None.
    With AUTO_REPLY_HOLD_MINUTES=0 it is sent at once through the same claim (no held step is audited).
    Never raises; if the hold cannot be stored the ticket is closed as blocked so it follows the normal human flow."""
    try:
        if not db.query("UPDATE tickets SET auto_reply_state='held' OUTPUT inserted.id AS id WHERE id=? AND auto_reply_state='eligible'", (tid,)):
            return None
    except Exception:  # noqa: BLE001
        return None
    try:
        t = db.query("SELECT auto_reply_text, auto_reply_sources, auto_reply_prompt FROM tickets WHERE id=?", (tid,))[0]
        fixed = (t["auto_reply_prompt"] or "").startswith("fixed:")   # a reply written in code (an action message or the off-topic reply), not by the AI
        text = _signed(t["auto_reply_text"]) if fixed else t["auto_reply_text"]
        ids = [s["id"] for s in json.loads(t["auto_reply_sources"] or "[]")]
        rid = db.execute("INSERT replies (ticket_id, draft, sources, status, source, send_after, fixed) "
                         "VALUES (?,?,?, 'held', 'ai', DATEADD(MINUTE, ?, SYSUTCDATETIME()), ?)",
                         (tid, text, json.dumps(ids), config.AUTO_REPLY_HOLD_MINUTES, fixed))
        if config.AUTO_REPLY_HOLD_MINUTES == 0:   # no hold set: no held step, the same atomic claim sends it right now
            send_due(only=rid)
            return rid
        db.audit(ACTOR, "auto_reply_held", f"ticket={tid} reply={rid} hold_minutes={config.AUTO_REPLY_HOLD_MINUTES}", ticket_id=tid,
                 outcome=f"Held for {config.AUTO_REPLY_HOLD_MINUTES} minute{"" if config.AUTO_REPLY_HOLD_MINUTES == 1 else "s"}; the assignee or the ops lead can cancel or edit it before it is sent")
        return rid
    except Exception as e:  # noqa: BLE001
        log.warning("holding the auto-reply of ticket %s failed: %s: %s", tid, type(e).__name__, e)
        try:
            db.execute("UPDATE tickets SET auto_reply_state='blocked', auto_reply_reason=? WHERE id=?",
                       ("Not sent automatically: the reply could not be held", tid))
            db.audit(ACTOR, "auto_reply_blocked", f"ticket={tid}", ticket_id=tid, outcome="Not sent automatically: the reply could not be held")
        except Exception:  # noqa: BLE001
            pass
        return None


# ------------------------------------------------------------------ send
def _finish_sent(reply: dict, ticket: dict) -> None:
    """Records a delivered AI reply: reply sent, ticket waiting for the customer and marked answered by the AI, and the audit row with what was used."""
    db.execute("UPDATE replies SET status='sent', reviewer=?, decided_at=SYSUTCDATETIME() WHERE id=?", (ACTOR, reply["id"]))
    lifecycle.mark_replied(ticket["id"], ", auto_reply_state='sent'")
    docs = [s["id"] for s in json.loads(ticket["auto_reply_sources"] or "[]")]
    followup = bool(ticket.get("reopened_at"))   # only the one follow-up after a reopen is ever sent for a reopened ticket
    now = config.AUTO_REPLY_HOLD_MINUTES == 0
    db.audit(ACTOR, "auto_reply_followup_sent" if followup else "auto_reply_sent_now" if now else "auto_reply_sent", json.dumps({"ticket_id": ticket["id"], "reply": reply["id"], "documents": docs,
             "confidence": ticket["auto_reply_confidence"], "model": ticket["auto_reply_model"], "prompts": ticket["auto_reply_prompt"]}),
             ticket_id=ticket["id"], outcome=(("Follow-up sent by the AI, answering the customer's note; " if followup else "AI reply sent straight away (no hold set); ") if now
                      else ("Follow-up sent by the AI after the hold, answering the customer's note; " if followup else "Answered by the AI after the hold; "))
             + "the ticket now waits for the customer")


def _fail(reply: dict, ticket_id: int, reason: str) -> None:
    """Marks a reply that could not be sent as failed and sends the ticket back to the normal human flow, audited."""
    db.execute("UPDATE replies SET status='failed', decided_at=SYSUTCDATETIME() WHERE id=?", (reply["id"],))
    db.execute("UPDATE tickets SET auto_reply_state='blocked', auto_reply_reason=? WHERE id=?", (reason[:400], ticket_id))
    db.audit(ACTOR, "auto_reply_blocked", f"ticket={ticket_id} reply={reply['id']}", ticket_id=ticket_id, outcome=reason)


def _cancel_row(reply_id: int, ticket_id: int, actor: str, why: str) -> None:
    """Closes a held or claimed reply as cancelled (ticket state cancelled, normal flow) and audits who and why."""
    db.execute("UPDATE replies SET status='cancelled', decided_at=SYSUTCDATETIME() WHERE id=?", (reply_id,))
    db.execute("UPDATE tickets SET auto_reply_state='cancelled' WHERE id=?", (ticket_id,))
    db.audit(actor, "auto_reply_cancelled", f"ticket={ticket_id} reply={reply_id}", ticket_id=ticket_id, outcome=why)


def _send_one(reply_id: int) -> bool:
    """Sends one claimed reply: cancels it if the switch is off now, else delivers it through the outbox. True when sent."""
    reply = db.query("SELECT * FROM replies WHERE id=?", (reply_id,))[0]
    ticket = db.query("SELECT * FROM tickets WHERE id=?", (reply["ticket_id"],))[0]
    if not auto_reply.is_enabled():
        _cancel_row(reply_id, ticket["id"], ACTOR, "Auto-reply was switched off before this was sent")
        return False
    if reply_checks.signed_by_staff(reply["draft"]):
        _fail(reply, ticket["id"], "Not sent automatically: " + reply_checks.STAFF_SIGNOFF)
        return False
    try:
        outbox.deliver(reply, ticket)
    except Exception as e:  # noqa: BLE001  (a transport failure is recorded, never retried: no risk of a double send)
        _fail(reply, ticket["id"], f"Not sent automatically: delivery failed ({str(e)[:200]})")
        return False
    _finish_sent(reply, ticket)
    return True


def send_due(only: int | None = None) -> int:
    """Sends every held AI reply whose hold has ended (or just reply `only`) and returns how many were sent. Never raises.
    The claim is one UPDATE, so two runners (or a restart mid-run) cannot send the same reply twice."""
    sent = 0
    try:
        due = db.query("UPDATE replies SET status='sending' OUTPUT inserted.id AS id WHERE status='held' AND source='ai' "
                       "AND send_after <= SYSUTCDATETIME()" + ("" if only is None else " AND id = ?"), () if only is None else (only,))
    except Exception:  # noqa: BLE001
        return 0
    for row in due:
        try:
            sent += _send_one(row["id"])
        except Exception as e:  # noqa: BLE001  (the row stays 'sending'; recover_sending settles it at the next start)
            log.warning("sending auto-reply %s failed: %s: %s", row["id"], type(e).__name__, e)
    return sent


def recover_sending() -> int:
    """Settles replies a stopped server left in 'sending': completed if the outbox shows it was delivered, otherwise failed.
    Never delivers anything itself, so nothing can be sent twice. Returns how many it settled; never raises."""
    try:
        rows = db.query("SELECT r.id FROM replies r WHERE r.status='sending' AND r.source='ai'")
        for r in rows:
            reply = db.query("SELECT * FROM replies WHERE id=?", (r["id"],))[0]
            ticket = db.query("SELECT * FROM tickets WHERE id=?", (reply["ticket_id"],))[0]
            out = db.query("SELECT status FROM outbox WHERE reply_id=?", (reply["id"],))
            if out and out[0]["status"] == "delivered":
                _finish_sent(reply, ticket)
            else:
                _fail(reply, ticket["id"], "Not sent automatically: the send was interrupted")
        return len(rows)
    except Exception:  # noqa: BLE001
        return 0


def _loop() -> None:
    """Calls send_due and the auto-close job every few seconds until stopped."""
    while not _stop.wait(config.AUTO_REPLY_POLL_SECONDS):
        send_due()
        lifecycle.close_due()


def start_poller() -> None:
    """Starts the background sender thread (once), unless AUTO_REPLY_POLLER is off."""
    global _thread
    if not config.AUTO_REPLY_POLLER or (_thread and _thread.is_alive()):
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="auto-reply-sender", daemon=True)
    _thread.start()


def stop_poller() -> None:
    """Asks the background sender to stop (it is a daemon thread, so a hard stop loses nothing: the hold is stored)."""
    _stop.set()


# ------------------------------------------------------------------ cancel and edit
class EditIn(BaseModel):
    """The new text of a held AI reply."""
    text: str


def _held_reply(reply_id: int, user: dict, action: str) -> dict:
    """Loads an AI reply for cancel or edit: 404 if it is not one, 403 unless the user is the assignee or the lead."""
    rows = db.query("SELECT id, ticket_id, status FROM replies WHERE id=? AND source IN ('ai', 'ai_edited')", (reply_id,))
    if not rows:
        raise HTTPException(404, "reply not found")
    team.require_decide(user, rows[0]["ticket_id"], action)
    return rows[0]


@router.post("/auto-replies/{reply_id}/cancel")
def cancel(reply_id: int, user: dict = OPS_USER):
    """Cancels a held AI reply as the signed-in assignee or ops lead; the ticket returns to the normal flow and is never auto-replied again.
    409 if it was already sent, cancelled or is being sent."""
    reply = _held_reply(reply_id, user, "cancel")
    if not db.query("UPDATE replies SET status='cancelled', decided_at=SYSUTCDATETIME() OUTPUT inserted.id AS id "
                    "WHERE id=? AND status='held'", (reply_id,)):
        raise HTTPException(409, f"This AI reply can no longer be cancelled (it is {_say(reply_id)}).")
    db.execute("UPDATE tickets SET auto_reply_state='cancelled' WHERE id=?", (reply["ticket_id"],))
    db.audit(user["username"], "auto_reply_cancelled", f"ticket={reply['ticket_id']} reply={reply_id}", ticket_id=reply["ticket_id"],
             outcome="Cancelled during the hold; the ticket continues in the normal flow")
    return {"reply_id": reply_id, "status": "cancelled"}


@router.post("/auto-replies/{reply_id}/edit")
def edit(reply_id: int, body: EditIn, user: dict = OPS_USER):
    """Turns a held AI reply into an ordinary pending draft with the edited text, which only the normal approve route can send.
    Same permissions as cancel; 409 once it is no longer held."""
    reply = _held_reply(reply_id, user, "edit")
    text = body.text.strip()
    if not text or len(text) > MAX_EDIT_CHARS:
        raise HTTPException(422, f"Write the reply (1 to {MAX_EDIT_CHARS} characters).")
    if not db.query("UPDATE replies SET draft=?, status='pending', source='ai_edited', send_after=NULL OUTPUT inserted.id AS id "
                    "WHERE id=? AND status='held'", (text, reply_id)):
        raise HTTPException(409, f"This AI reply can no longer be edited (it is {_say(reply_id)}).")
    db.execute("UPDATE tickets SET status='drafted', auto_reply_state='edited' WHERE id=?", (reply["ticket_id"],))
    db.audit(user["username"], "auto_reply_edited", f"ticket={reply['ticket_id']} reply={reply_id}", ticket_id=reply["ticket_id"],
             outcome="Edited during the hold; it is now a normal draft that needs approval")
    return {"reply_id": reply_id, "status": "pending"}


def _say(reply_id: int) -> str:
    """Describes a reply's status for a 409 message."""
    rows = db.query("SELECT status FROM replies WHERE id=?", (reply_id,))
    return {"sending": "being sent", "sent": "already sent"}.get(rows[0]["status"], rows[0]["status"]) if rows else "gone"


# ------------------------------------------------------------------ the lead's switch
class SettingIn(BaseModel):
    """The auto-reply switch."""
    enabled: bool


def _counts_today() -> dict:
    """Counts today's (UTC) automatic replies by state, plus how many are held right now."""
    rows = db.query("SELECT auto_reply_state AS s, COUNT(*) AS n FROM tickets WHERE auto_reply_state IN ('eligible','held','sent') "
                    "AND auto_reply_at >= CAST(CAST(SYSUTCDATETIME() AS DATE) AS DATETIME2) GROUP BY auto_reply_state")
    counts = {r["s"]: r["n"] for r in rows}
    held = db.query("SELECT COUNT(*) AS n FROM replies WHERE status='held' AND source='ai'")[0]["n"]
    return {"eligible": counts.get("eligible", 0), "held": counts.get("held", 0), "sent": counts.get("sent", 0), "held_now": held}


def _settings_view() -> dict:
    """The settings card data: the switch, the read-only limits from config and today's counts."""
    return {"enabled": auto_reply.is_enabled(), "threshold": config.AUTO_REPLY_THRESHOLD, "hold_minutes": config.AUTO_REPLY_HOLD_MINUTES,
            "per_customer_limit": config.AUTO_REPLY_PER_CUSTOMER_PER_DAY, "today": _counts_today()}


@router.get("/settings/auto-reply")
def get_setting(user: dict = LEAD_USER):
    """Shows the auto-reply switch, its limits and today's counts (ops lead only)."""
    return _settings_view()


@router.put("/settings/auto-reply")
def put_setting(body: SettingIn, user: dict = LEAD_USER):
    """Turns auto-reply on or off as the signed-in lead, audited with the old and new value. Turning it off cancels every held reply at once."""
    before = auto_reply.is_enabled()
    if before != body.enabled:
        db.execute("UPDATE app_settings SET setting_value=?, updated_by=?, updated_at=SYSUTCDATETIME() WHERE setting_key='auto_reply_enabled'",
                   ("1" if body.enabled else "0", user["username"]))
        db.audit(user["username"], "settings_changed", f"auto_reply_enabled: {'on' if before else 'off'} -> {'on' if body.enabled else 'off'}",
                 outcome=f"Auto-reply switched {'on' if body.enabled else 'off'}")
        if not body.enabled:
            for r in db.query("UPDATE replies SET status='cancelled', decided_at=SYSUTCDATETIME() OUTPUT inserted.id AS id, inserted.ticket_id AS tid "
                              "WHERE status='held' AND source='ai'"):
                db.execute("UPDATE tickets SET auto_reply_state='cancelled' WHERE id=?", (r["tid"],))
                db.audit(user["username"], "auto_reply_cancelled", f"ticket={r['tid']} reply={r['id']}", ticket_id=r["tid"],
                         outcome="Cancelled because the lead switched auto-reply off")
    return _settings_view()
