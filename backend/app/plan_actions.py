"""BR-27 A3: pause or cancel the Lumo AI Pro plan. Only the customer's own click changes the plan.

Two ways in, one set of rules: the AI proposes on a ticket (a `pending_actions` row the customer confirms on the ticket page), or the
customer uses the Account page (no ticket). Every route checks the signed-in customer owns the action and the plan; every change is
audited with their username and can be undone for 24 hours. Nothing here refunds or charges anything (mock billing: display only)."""
import json
import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from . import auth, db, lifecycle, lumo, outbox

PAUSE_DAYS = 30
UNDO_HOURS = 24
PROPOSAL_DAYS = 7
DAILY_LIMIT = 10              # plan changes one customer may make per UTC day
CHOICES = {"pause": "pause_plan", "cancel": "cancel_plan"}
_PAUSE_WORDS = re.compile(r"\b(?:pause|paused|pausing|hold|suspend|freeze|break)\b", re.I)
_CANCEL_WORDS = re.compile(r"\bcancel(?:l?ed|l?ing)?\b", re.I)
CUSTOMER = Depends(auth.require_customer)
router = APIRouter(prefix="/api/portal", tags=["portal"])


class ChoiceIn(BaseModel):
    """The customer's choice on a card or on the Account page: "pause" or "cancel"."""
    choice: str


def current_plan(customer_id: int) -> dict | None:
    """Returns the customer's latest subscription row (id, plan_code, status, renews_at, paused_until), or None. Filters by customer in SQL."""
    rows = db.query("SELECT TOP 1 id, plan_code, status, renews_at, paused_until FROM subscriptions WHERE customer_id = ? ORDER BY id DESC", (customer_id,))
    return rows[0] if rows else None


def highlight(text: str) -> str | None:
    """Guesses from the ticket words which button to highlight ("pause", "cancel"), or None when both or neither are mentioned.
    It only highlights a button: the customer always chooses."""
    pause, cancel = bool(_PAUSE_WORDS.search(text or "")), bool(_CANCEL_WORDS.search(text or ""))
    return "pause" if pause and not cancel else "cancel" if cancel and not pause else None


def propose(ticket_id: int, customer_id: int, plan: dict, mark: str | None) -> int:
    """Records an offer for a ticket (status proposed). The plan is not touched; the customer's confirm click does that."""
    aid = db.execute("INSERT pending_actions (ticket_id, customer_id, kind, params, status) VALUES (?,?,?,?, 'proposed')",
                     (ticket_id, customer_id, CHOICES["cancel" if mark == "cancel" else "pause"],
                      json.dumps({"subscription_id": plan["id"], "highlight": mark})))
    db.audit("auto_reply", "plan_action_proposed", f"action={aid} subscription={plan['id']} highlight={mark}", ticket_id=ticket_id,
             outcome="Offer to pause or cancel the plan recorded; only the customer can confirm it")
    return aid


def _params(row: dict) -> dict:
    """Reads an action's stored parameters; anything unreadable counts as empty."""
    try:
        return json.loads(row["params"] or "{}")
    except ValueError:
        return {}


def _apply(customer_id: int, sub_id: int, choice: str) -> bool:
    """Changes one of this customer's active subscriptions in a single guarded UPDATE; False when it is not theirs or no longer active.
    Pause: paused for 30 days. Cancel: ends at the renewal date. Both leave payments and refunds alone."""
    if choice == "pause":
        sql = ("UPDATE subscriptions SET status='paused', paused_until=CAST(DATEADD(DAY, ?, SYSUTCDATETIME()) AS DATE) OUTPUT inserted.id AS id "
               "WHERE id=? AND customer_id=? AND status='active'")
        args = (PAUSE_DAYS, sub_id, customer_id)
    else:
        sql = "UPDATE subscriptions SET status='cancelling' OUTPUT inserted.id AS id WHERE id=? AND customer_id=? AND status='active'"
        args = (sub_id, customer_id)
    return bool(db.query(sql, args))


def _notify(user: dict, subject: str, text: str) -> None:
    """Emails the customer what changed (mock transport); a failed send is recorded in the outbox and never blocks the change."""
    email = db.query("SELECT email FROM users WHERE id=?", (user["id"],))[0]["email"]
    if not email:
        return
    try:
        outbox.deliver_notice("plan_notice", email, subject, f"Hello {user['display_name']},\n\n{text}\n\nLumo support")
    except Exception:  # noqa: BLE001
        pass


def _result_text(choice: str, plan: dict) -> str:
    """Writes the plain sentence for a change: what happened and until when."""
    d = lumo._iso(plan["renews_at"]) if plan["renews_at"] else None
    if choice == "pause":
        return f"Your Lumo AI Pro plan is paused for {PAUSE_DAYS} days. You can undo this for {UNDO_HOURS} hours from your account page or your ticket."
    return (f"Your Lumo AI Pro plan will end on {d}. " if d else "Your Lumo AI Pro plan will end at the end of the current period. ") \
        + f"You can undo this for {UNDO_HOURS} hours from your account page or your ticket."


def view(action: dict | None) -> dict | None:
    """The customer's shape of an action row: id, what it is, its state and the undo deadline; nothing internal."""
    if not action:
        return None
    return {"id": action["id"], "choice": "cancel" if action["kind"] == "cancel_plan" else "pause", "status": action["status"],
            "undo_until": lumo._iso(action["undo_until"]) if action["status"] == "confirmed" and action["in_undo_window"] else None}


def _one(aid: int, customer_id: int) -> dict:
    """Loads one action of this customer with whether it is still undoable and whether its offer expired; another customer's id is a 404."""
    rows = db.query("SELECT *, CASE WHEN undo_until > SYSUTCDATETIME() THEN 1 ELSE 0 END AS in_undo_window, "
                    "CASE WHEN proposed_at < DATEADD(DAY, ?, SYSUTCDATETIME()) THEN 1 ELSE 0 END AS stale "
                    "FROM pending_actions WHERE id = ? AND customer_id = ? AND kind IN ('pause_plan','cancel_plan')", (-PROPOSAL_DAYS, aid, customer_id))
    if not rows:
        raise HTTPException(404, "not found")
    return rows[0]


def _answer(aid: int, user: dict) -> dict:
    """Returns the fresh action and plan after a change, in the customer's shape."""
    return {"action": view(_one(aid, user["id"])), "plan": lumo.get_plan(user["id"])}


def card_for_ticket(ticket_id: int, customer_id: int) -> dict | None:
    """Returns the plan card for a customer's own ticket, or None. It appears only after the reply that offers it was actually sent."""
    if not db.query("SELECT 1 AS x FROM tickets WHERE id=? AND customer_user_id=? AND auto_reply_state='sent'", (ticket_id, customer_id)):
        return None
    rows = db.query("SELECT TOP 1 id FROM pending_actions WHERE ticket_id=? AND customer_id=? AND kind IN ('pause_plan','cancel_plan') ORDER BY id DESC", (ticket_id, customer_id))
    if not rows:
        return None
    a = _one(rows[0]["id"], customer_id)
    plan = current_plan(customer_id)
    offered = _params(a).get("subscription_id")
    status = "expired" if a["status"] == "proposed" and a["stale"] else a["status"]
    can = status == "proposed" and bool(plan) and plan["id"] == offered and plan["status"] == "active"
    return {**view({**a, "status": status}), "highlight": _params(a).get("highlight"), "can_confirm": can,
            "plan": lumo.get_plan(customer_id)}


def for_ops(ticket_id: int) -> list[dict]:
    """Lists a ticket's offers and what the customer did, for the ops ticket page (read only: nobody but the customer can act)."""
    return [{"id": r["id"], "kind": r["kind"], "status": r["status"], "highlight": _params(r).get("highlight"), "order": _params(r).get("order_number") or _params(r).get("invoice_number"),
             "proposed_at": lumo._iso(r["proposed_at"]), "decided_at": lumo._iso(r["decided_at"]), "undo_until": lumo._iso(r["undo_until"])}
            for r in db.query("SELECT * FROM pending_actions WHERE ticket_id=? ORDER BY id", (ticket_id,))]


def _check_choice(choice: str) -> str:
    """Accepts "pause" or "cancel" and refuses anything else with a 422."""
    if choice not in CHOICES:
        raise HTTPException(422, "Choose pause or cancel.")
    return choice


@router.post("/actions/{aid}/confirm")
def confirm(aid: int, body: ChoiceIn, user: dict = CUSTOMER):
    """Performs the customer's chosen change for an offer on their ticket: pause for a month, or end at the renewal date.
    The offer is claimed in one UPDATE (it works once); if the plan changed meanwhile nothing is done."""
    choice = _check_choice(body.choice)
    a = _one(aid, user["id"])
    if a["status"] != "proposed":
        raise HTTPException(409, "This offer was already answered.")
    if a["stale"]:
        db.execute("UPDATE pending_actions SET status='expired', decided_at=SYSUTCDATETIME() WHERE id=? AND status='proposed'", (aid,))
        raise HTTPException(409, "This offer has expired. You can still change your plan from your account page.")
    claimed = db.query("UPDATE pending_actions SET status='confirmed', kind=?, decided_at=SYSUTCDATETIME(), undo_until=DATEADD(HOUR, ?, SYSUTCDATETIME()) "
                       "OUTPUT inserted.id AS id WHERE id=? AND customer_id=? AND status='proposed'", (CHOICES[choice], UNDO_HOURS, aid, user["id"]))
    if not claimed:
        raise HTTPException(409, "This offer was already answered.")
    sub_id = _params(a).get("subscription_id")
    if not sub_id or not _apply(user["id"], sub_id, choice):
        db.execute("UPDATE pending_actions SET status='expired', undo_until=NULL WHERE id=?", (aid,))
        db.audit(user["username"], "plan_action_failed", f"action={aid}", ticket_id=a["ticket_id"], outcome="The plan had changed, so nothing was done")
        raise HTTPException(409, "Your plan has changed since this offer, so nothing was done.")
    db.audit(user["username"], "plan_action_confirmed", f"action={aid} choice={choice} subscription={sub_id}", ticket_id=a["ticket_id"],
             outcome=f"Customer confirmed: {choice} the plan")
    _notify(user, "Your Lumo AI Pro plan", _result_text(choice, current_plan(user["id"])))
    lifecycle.solve_by_action(a["ticket_id"], user["username"])
    return _answer(aid, user)


@router.post("/actions/{aid}/decline")
def decline(aid: int, user: dict = CUSTOMER):
    """Records that the customer does not want the offered change; the plan is not touched."""
    a = _one(aid, user["id"])
    if not db.query("UPDATE pending_actions SET status='declined', decided_at=SYSUTCDATETIME() OUTPUT inserted.id AS id "
                    "WHERE id=? AND customer_id=? AND status='proposed'", (aid, user["id"])):
        raise HTTPException(409, "This offer was already answered.")
    db.audit(user["username"], "plan_action_declined", f"action={aid}", ticket_id=a["ticket_id"], outcome="Customer declined the offer")
    return _answer(aid, user)


@router.post("/actions/{aid}/undo")
def undo(aid: int, user: dict = CUSTOMER):
    """Puts the plan back to active within 24 hours of the change; later, or for someone else's action, it refuses."""
    a = _one(aid, user["id"])
    if a["status"] != "confirmed" or not a["in_undo_window"]:
        raise HTTPException(409, "This change can no longer be undone here. Please contact support.")
    if not db.query("UPDATE pending_actions SET status='undone', undo_until=NULL OUTPUT inserted.id AS id WHERE id=? AND customer_id=? AND status='confirmed'",
                    (aid, user["id"])):
        raise HTTPException(409, "This change can no longer be undone here. Please contact support.")
    sub_id = _params(a).get("subscription_id")
    if not db.query("UPDATE subscriptions SET status='active', paused_until=NULL OUTPUT inserted.id AS id WHERE id=? AND customer_id=? "
                    "AND status IN ('paused','cancelling')", (sub_id, user["id"])):
        db.execute("UPDATE pending_actions SET status='confirmed', undo_until=? WHERE id=?", (a["undo_until"], aid))
        raise HTTPException(409, "Your plan has changed since, so there is nothing to undo.")
    db.audit(user["username"], "plan_action_undone", f"action={aid} subscription={sub_id}", ticket_id=a["ticket_id"], outcome="Customer undid the change: the plan is active again")
    _notify(user, "Your Lumo AI Pro plan", "Your Lumo AI Pro plan is active again, as before.")
    return _answer(aid, user)


@router.post("/plan/change", status_code=201)
def change_plan(body: ChoiceIn, user: dict = CUSTOMER):
    """Self-service from the Account page: pause or cancel the customer's own active plan without a ticket. Same rules as the card:
    owner-checked, one guarded UPDATE, audited, undoable for 24 hours, at most 10 changes a day. The AI switch does not affect it."""
    choice = _check_choice(body.choice)
    used = db.query("SELECT COUNT(*) AS n FROM pending_actions WHERE customer_id=? AND kind IN ('pause_plan','cancel_plan') AND proposed_at >= CAST(CAST(SYSUTCDATETIME() AS DATE) AS DATETIME2)", (user["id"],))[0]["n"]
    if used >= DAILY_LIMIT:
        raise HTTPException(429, "You have changed your plan several times today. Please try again tomorrow or contact support.")
    plan = current_plan(user["id"])
    if not plan:
        raise HTTPException(409, "You don't have a Lumo AI Pro plan.")
    if plan["status"] != "active" or not _apply(user["id"], plan["id"], choice):
        raise HTTPException(409, "Your plan can't be changed right now because it is already " + {"paused": "paused", "cancelling": "set to end", "cancelled": "cancelled"}.get(plan["status"], "changed") + ".")
    aid = db.execute("INSERT pending_actions (ticket_id, customer_id, kind, params, status, decided_at, undo_until) VALUES (NULL,?,?,?, 'confirmed', SYSUTCDATETIME(), "
                     "DATEADD(HOUR, ?, SYSUTCDATETIME()))", (user["id"], CHOICES[choice], json.dumps({"subscription_id": plan["id"], "self_service": True}), UNDO_HOURS))
    db.audit(user["username"], "plan_action_confirmed", f"action={aid} choice={choice} subscription={plan['id']} self_service", outcome=f"Customer chose: {choice} the plan (Account page)")
    _notify(user, "Your Lumo AI Pro plan", _result_text(choice, current_plan(user["id"])))
    return _answer(aid, user)


def account_extras(customer_id: int) -> dict:
    """Returns what the Account page needs besides the plan: whether it can be changed now and the change still undoable, if any."""
    plan = current_plan(customer_id)
    rows = db.query("SELECT TOP 1 *, CASE WHEN undo_until > SYSUTCDATETIME() THEN 1 ELSE 0 END AS in_undo_window FROM pending_actions "
                    "WHERE customer_id=? AND kind IN ('pause_plan','cancel_plan') AND status='confirmed' AND undo_until > SYSUTCDATETIME() ORDER BY id DESC", (customer_id,))
    return {"can_change": bool(plan and plan["status"] == "active"), "plan_action": view(rows[0]) if rows else None}
