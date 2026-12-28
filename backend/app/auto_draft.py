"""BR-24 part 2b: after a new ticket is analysed, the AI drafts a reply for tickets that need a person to answer.

The draft is an ordinary pending reply made by the reply agent (which has no send tool); only the assignee or the lead
can approve, edit, regenerate or reject it, exactly as for a draft made by a click. It runs only from the automatic
analysis, once per ticket (the state column is an atomic claim), and never raises. The lead's switch is on by default."""
import json
import logging

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from llm.errors import translate
from security import untrusted
from usage_tracking import usage_context

from . import agent, auth, config, cost_cap, db
from .prompts import active_version

log = logging.getLogger("opspilot")
router = APIRouter(prefix="/api", tags=["auto-draft"])
LEAD_USER = Depends(auth.require_lead)
ACTOR = "system"
PREFIX = "No automatic draft: "
NEEDED = "No draft needed"   # a reason that starts like this is shown as it is, without the "No automatic draft:" prefix


class SettingIn(BaseModel):
    """The auto-draft switch."""
    enabled: bool


def is_enabled() -> bool:
    """Reads the lead's auto-draft switch (on unless the row says 0; a missing row counts as on)."""
    rows = db.query("SELECT setting_value FROM app_settings WHERE setting_key='auto_draft_enabled'")
    return not rows or rows[0]["setting_value"].strip() != "0"


def _claim(tid: int) -> bool:
    """Marks the ticket as being considered; False when it was considered before (the single UPDATE is the lock)."""
    return bool(db.query("UPDATE tickets SET auto_draft_state='drafting', auto_draft_at=SYSUTCDATETIME() OUTPUT inserted.id AS id "
                         "WHERE id=? AND auto_draft_state IS NULL", (tid,)))


def _skip_reason(t: dict) -> str | None:
    """Gives the first reason this ticket gets no automatic draft, or None when it should get one."""
    if t["auto_reply_state"] == "sent":
        return "No draft needed: the AI replied"
    if t["auto_reply_state"] in ("held", "eligible"):
        return "No draft needed: the AI is replying"
    if t["status"] == "resolved":
        return "the ticket is already resolved"
    if t["status"] == "waiting_customer":
        return "No draft needed: a reply was already sent"
    if t["status"] != "triaged" or not t["category"]:
        return "the analysis did not finish"
    if db.query("SELECT 1 AS x FROM replies WHERE ticket_id=? AND status IN ('pending', 'held', 'sending')", (t["id"],)):
        return "the ticket already has a draft"
    if not is_enabled():
        return "auto-draft is switched off"
    if t["injection_suspected"] is not False or untrusted.warnings(f"{t['subject']}\n{t['body']}\n{t.get('reopen_note') or ''}"):
        return "the text looks like instructions to the AI"
    if cost_cap.reached():
        return "daily AI cost limit reached"
    return None


def _record(tid: int, state: str, reason: str | None, reply_id: int | None = None) -> None:
    """Stores the outcome on the ticket: state, the reason shown to ops, and the reply id when drafted."""
    db.execute("UPDATE tickets SET auto_draft_state=?, auto_draft_reason=?, auto_draft_reply_id=?, auto_draft_at=SYSUTCDATETIME() WHERE id=?",
               (state, reason, reply_id, tid))


@usage_context.for_ticket("tid")
def consider(tid: int, reopened: bool = False, why: str | None = None) -> None:
    """Drafts a reply for the ticket unless a skip rule applies, once per ticket (once per reopen: the reopen route clears the state); never raises.
    A failure leaves the manual Draft reply button and is audited as auto_draft_failed; a draft after a reopen is audited as auto_draft_after_reopen, with `why` (the reason a person takes over) shown with it."""
    try:
        if not _claim(tid):
            return
        t = db.query("SELECT * FROM tickets WHERE id=?", (tid,))[0]
        skip = _skip_reason(t)
        if skip:
            said = skip if skip.startswith(NEEDED) else PREFIX + skip
            _record(tid, "skipped", said)
            db.audit(ACTOR, "auto_draft_skipped", f"ticket={tid}", ticket_id=tid, outcome=said)
            return
        models = {"model": config.MODEL, "prompts": f"draft_system:{active_version('draft_system')},draft_user:{active_version('draft_user')}"}
        try:
            rid = agent.draft(tid, task="auto_draft")
        except Exception as e:  # noqa: BLE001
            reason = f"the AI could not write the draft ({translate(e).detail})"[:380]
            log.warning("auto-draft of ticket %s failed: %s: %s", tid, type(e).__name__, e)
            _record(tid, "failed", PREFIX + reason)
            db.audit(ACTOR, "auto_draft_failed", json.dumps({"ticket_id": tid, "error": type(e).__name__, **models}), ticket_id=tid,
                     outcome=PREFIX + reason + ". Use Draft reply to try again.")
            return
        _record(tid, "drafted", why if reopened else None, rid)
        db.audit(ACTOR, "auto_draft_after_reopen" if reopened else "auto_draft_created", json.dumps({"ticket_id": tid, "reply_id": rid, **models}), ticket_id=tid,
                 outcome=f"Draft prepared for the customer's note, waiting for approval by the assignee or the ops lead. {why or ''}".strip() if reopened
                 else "Drafted by AI, waiting for approval by the assignee or the ops lead")
    except Exception:  # noqa: BLE001
        log.warning("auto-draft of ticket %s: database problem", tid)  # nothing more can be recorded; the manual Draft reply button still works


def _view() -> dict:
    """The auto-draft switch as the Settings page shows it."""
    return {"enabled": is_enabled()}


@router.get("/settings/auto-draft")
def get_setting(user: dict = LEAD_USER):
    """Shows the auto-draft switch (ops lead only)."""
    return _view()


@router.put("/settings/auto-draft")
def put_setting(body: SettingIn, user: dict = LEAD_USER):
    """Turns auto-draft on or off as the signed-in lead, audited with the old and new value.
    Drafts already made stay; only new tickets are affected."""
    before = is_enabled()
    if before != body.enabled:
        value = "1" if body.enabled else "0"
        if db.query("SELECT 1 AS x FROM app_settings WHERE setting_key='auto_draft_enabled'"):
            db.execute("UPDATE app_settings SET setting_value=?, updated_by=?, updated_at=SYSUTCDATETIME() WHERE setting_key='auto_draft_enabled'",
                       (value, user["username"]))
        else:
            db.execute("INSERT app_settings (setting_key, setting_value, updated_by) VALUES ('auto_draft_enabled', ?, ?)", (value, user["username"]))
        db.audit(user["username"], "settings_changed", f"auto_draft_enabled: {'on' if before else 'off'} -> {'on' if body.enabled else 'off'}",
                 outcome=f"Auto-draft switched {'on' if body.enabled else 'off'}")
    return _view()
