"""After a customer presses "No, I still need help": re-analyse the ticket once, then either one AI follow-up or a person with a draft.

The AI follow-up is allowed only for the first reopen of a ticket, when the lead's switch is on and every existing auto-reply check
passes for the customer's note; it is held and sent only by the fixed job in auto_send. Everything else gets an ordinary pending draft
that a person approves (auto_draft). Nothing here sends anything, and the AI has no send tool."""
import logging
import re

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from llm.errors import translate

from . import agent, assignment, auth, auto_draft, auto_reply, auto_send, config, cost_cap, db

log = logging.getLogger("opspilot")
router = APIRouter(prefix="/api", tags=["reopen-followup"])
LEAD_USER = Depends(auth.require_lead)
SETTING_KEY = "reopen_followup_enabled"
ACTOR = "system"
SECOND = "Second request for help: a person takes over"
ACTION = "This ticket is about an order, password, plan, address or invoice action: a person takes over"
OFF = "AI follow-up after a reopen is switched off: a person takes over"
REPEAT = "The note repeats the original question or only says the answer did not help: a person takes over"
_NO_HELP = re.compile(r"\b(?:did not|didn't|didnt|does not|doesn't|doesnt|not|no|never)\b.{0,30}\b(?:help|helped|helpful|work|worked|solve|solved|fix|fixed|answer|answered)\b", re.I)
_STOP = {"the", "and", "for", "you", "your", "are", "was", "with", "that", "this", "have", "has", "but", "not", "can", "how", "what", "when",
         "why", "where", "would", "could", "please", "still", "need", "help", "from", "about", "there", "they", "them", "its", "it's", "any", "can't",
         "long", "does", "take", "takes", "much", "many", "really", "actually", "just", "tell", "know", "then", "also", "well"}   # question filler, so "how long does it take" is not shared content


class SettingIn(BaseModel):
    """The AI follow-up switch."""
    enabled: bool


def is_enabled() -> bool:
    """Reads the lead's follow-up switch; with no stored value it is on in development and off elsewhere."""
    rows = db.query("SELECT setting_value FROM app_settings WHERE setting_key=?", (SETTING_KEY,))
    return rows[0]["setting_value"].strip() == "1" if rows else config.ENV == "development"


def _words(text: str) -> set[str]:
    """Returns the meaningful lower-case words (3+ letters, no filler) of a text, for comparing two texts."""
    return {w for w in re.findall(r"[a-z0-9]+", text.lower().replace("\u2019", "'")) if len(w) > 2 and w not in _STOP}


def repeats(note: str | None, original: str) -> bool:
    """Tells whether the note adds nothing new: empty, a short "that did not help", or a reuse of the original question's topic words.
    A different question on the same topic (battery life, then charging time) is new."""
    mine = _words(note or "")
    if not mine:
        return True
    if len((note or "").split()) <= 15 and _NO_HELP.search((note or "").replace("\u2019", "'")):
        return True
    theirs = _words(original)
    shared = mine & theirs
    # A repeat reuses at least half of the original's topic words, or is two or more topic words that all come from the original;
    # one shared word in a short note (a new question on the same topic) is not a repeat.
    return bool(theirs) and (len(shared) / len(theirs) >= 0.5 or (len(mine) >= 2 and mine <= theirs))


def _reassign_if_category_changed(tid: int, before: dict) -> str:
    """Moves the ticket to the best person for its new category by the normal rules, and returns a sentence for the audit log.
    The current assignee stays when the category did not change, when they are still the best pick, or when nobody else can take it."""
    now = db.query("SELECT category, priority, customer_email, assigned_to FROM tickets WHERE id=?", (tid,))[0]
    if now["category"] == before["category"] or before["assigned_to"] is None:
        return "category unchanged, assignee kept" if now["category"] == before["category"] else "assignee set by the normal rules"
    why = f"The category changed from {before['category']} to {now['category']} after the customer asked for more help. "
    people = assignment.load_roster()
    facts = assignment.TicketFacts(now["category"], now["priority"], assignment.continuity_resolver(None, now["customer_email"]))
    for cand in assignment.decide(people, facts).ranked:
        if cand.person.id == now["assigned_to"]:
            return "category changed, the current assignee is still the best fit and stays"
        if assignment.assign(tid, cand.person.id, "fallback", why + f"Rule-based choice: {cand.explain()}", ACTOR).ok:
            return f"category changed, reassigned to {cand.person.username}"
    return "category changed, nobody else could take it so the assignee stays"


def _reanalyse(tid: int) -> str | None:
    """Runs the existing triage once on the original message, the earlier reply and the customer's note, and audits the change.
    Returns a reason when it could not run (cost limit or an AI failure), else None."""
    if cost_cap.reached():
        return "daily AI cost limit reached"
    before = db.query("SELECT category, priority, sentiment, assigned_to FROM tickets WHERE id=?", (tid,))[0]
    try:
        agent.triage(tid, task="auto_triage")
    except Exception as e:  # noqa: BLE001
        log.warning("re-analysis of ticket %s failed: %s: %s", tid, type(e).__name__, e)
        reason = f"The re-analysis failed ({translate(e).detail}): a person takes over"[:380]
        db.audit("agent", "reopen_reanalysis_failed", f"ticket={tid} {type(e).__name__}", ticket_id=tid, outcome=reason)
        return reason
    moved = _reassign_if_category_changed(tid, before)
    after = db.query("SELECT category, priority, sentiment FROM tickets WHERE id=?", (tid,))[0]
    changes = [f"{k} {before[k]} to {after[k]}" for k in ("category", "priority") if before[k] != after[k]]
    db.audit("agent", "reopen_reanalysed", f"ticket={tid}", ticket_id=tid,
             outcome=("Changed: " + ", ".join(changes) if changes else "Nothing changed") + f"; {moved}")
    return None


def _follow_up(tid: int, ticket: dict) -> str | None:
    """Tries the one AI follow-up through the existing auto-reply checks and the hold; returns why a person must take over, or None when it is held or already sent."""
    db.execute("UPDATE tickets SET auto_reply_state=NULL WHERE id=? AND auto_reply_state='reopened'", (tid,))
    earlier = db.query("SELECT TOP 1 draft FROM replies WHERE ticket_id=? AND status='sent' ORDER BY id DESC", (tid,))
    auto_reply.consider(tid, followup={"note": ticket["reopen_note"], "earlier": earlier[0]["draft"] if earlier else ""})
    auto_send.hold(tid)
    row = db.query("SELECT auto_reply_state, auto_reply_reason FROM tickets WHERE id=?", (tid,))[0]
    if row["auto_reply_state"] in ("held", "sent"):   # "sent" is the follow-up going out at once when no hold is set
        return None
    reason = (row["auto_reply_reason"] or "the checks did not pass").removeprefix("Not sent automatically: ")
    return f"AI follow-up not possible ({reason}): a person takes over"


def run(tid: int, first: bool) -> None:
    """Handles one reopen in the background: re-analyse, then the one AI follow-up (first reopen only) or a draft for a person. Never raises.
    The reopen route calls it once per reopen, so a double click cannot run it twice."""
    try:
        ticket = db.query("SELECT * FROM tickets WHERE id=?", (tid,))[0]
        why = _reanalyse(tid)
        if why is None:
            if not first:
                why = SECOND
            elif not is_enabled():
                why = OFF
            elif auto_reply.is_action(ticket) or auto_reply.is_action(db.query("SELECT * FROM tickets WHERE id=?", (tid,))[0]):   # before or after the re-analysis
                why = ACTION
            elif repeats(ticket["reopen_note"], f"{ticket['subject']} {ticket['body']}"):
                why = REPEAT
            else:
                why = _follow_up(tid, ticket)
        if why is not None:
            auto_draft.consider(tid, True, why)
    except Exception as e:  # noqa: BLE001
        log.warning("reopen handling of ticket %s failed: %s: %s", tid, type(e).__name__, e)


def _view() -> dict:
    """The AI follow-up switch as the Settings page shows it."""
    return {"enabled": is_enabled()}


@router.get("/settings/reopen-followup")
def get_setting(user: dict = LEAD_USER):
    """Shows the AI follow-up switch (ops lead only)."""
    return _view()


@router.put("/settings/reopen-followup")
def put_setting(body: SettingIn, user: dict = LEAD_USER):
    """Turns the AI follow-up on or off as the signed-in lead, audited with the old and new value; a reopen already handled is not changed."""
    before = is_enabled()
    value = "1" if body.enabled else "0"
    if db.query("SELECT 1 AS x FROM app_settings WHERE setting_key=?", (SETTING_KEY,)):
        db.execute("UPDATE app_settings SET setting_value=?, updated_by=?, updated_at=SYSUTCDATETIME() WHERE setting_key=?", (value, user["username"], SETTING_KEY))
    else:
        db.execute("INSERT app_settings (setting_key, setting_value, updated_by) VALUES (?, ?, ?)", (SETTING_KEY, value, user["username"]))
    if before != body.enabled:
        db.audit(user["username"], "settings_changed", f"{SETTING_KEY}: {'on' if before else 'off'} -> {'on' if body.enabled else 'off'}",
                 outcome=f"AI follow-up after a reopen switched {'on' if body.enabled else 'off'}")
    return _view()
