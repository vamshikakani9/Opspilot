"""BR-27 A3: the automatic reply to a request to pause or cancel the AI Pro plan. A fixed message, not written by the AI, that tells
the customer where to confirm. The plan is read by code from the ticket's own customer; the AI never passes an id and never changes anything."""
from . import action_settings, config, db, lumo, order_reply, plan_actions

ACTION = "plan_change"
ACTOR = "auto_reply"
# "cancel my subscription" is a normal request for this intent; "cancel/close/delete my account" still goes to a person.
ALLOWED_PHRASES = ("cancel my subscription",)
STATE_WORDS = {"paused": "already paused", "cancelling": "already set to end", "cancelled": "already cancelled"}


def intent(t: dict) -> bool:
    """Tells whether the AI read this ticket as a plan change request, whatever the switch says."""
    return t.get("action_intent") == ACTION


def applies(t: dict) -> bool:
    """Tells whether this ticket takes the plan change path: that intent and the lead's switch for it on."""
    return intent(t) and action_settings.is_enabled(ACTION)


def _row(key: str, passed: bool, text: str) -> dict:
    """Builds one check row in the shape the other auto-reply checks use."""
    return {"key": key, "passed": passed, "text": text}


def lookup(t: dict) -> tuple[list[dict], dict | None]:
    """Reads the ticket customer's own plan (audited) and applies the always-a-person rules. Returns the check rows in words
    and the plan when it is exactly one active plan, else None."""
    cid, tid = t["customer_user_id"], t["id"]
    if cid is None:
        return [_row("plan", False, "Not sent automatically: the ticket is not linked to a customer account")], None
    subs = db.query("SELECT id, plan_code, status, renews_at FROM subscriptions WHERE customer_id = ? ORDER BY id DESC", (cid,))
    db.audit(ACTOR, "plan_lookup", f"ticket={tid} subscriptions={len(subs)}", ticket_id=tid, outcome=f"Plans on the account counted: {len(subs)}")
    if not subs:
        return [_row("plan", False, "Not sent automatically: the account has no AI Pro plan")], None
    plan = subs[0]
    if plan["status"] != "active":
        return [_row("plan", True, f"Plan looked up: {lumo.PLANS[plan['plan_code']]} · {plan['status']}"),
                _row("plan_state", False, f"Not sent automatically: the plan is {STATE_WORDS[plan['status']]}, so a person handles it")], None
    if sum(s["status"] == "active" for s in subs) > 1:
        return [_row("plan", False, "Not sent automatically: the account has more than one active plan")], None
    return [_row("plan", True, f"Plan looked up: {lumo.PLANS[plan['plan_code']]} · active"), _row("plan_state", True, "The plan is active")], plan


def text(plan: dict) -> str:
    """Returns the full fixed reply: the plan and its renewal date, where to confirm, the undo window, then the footer."""
    date = order_reply.fmt_date(lumo._iso(plan["renews_at"]))
    renew = f", which renews on {date}" if date else ""
    ends = f"so it ends on {date}" if date else "so it ends at the end of the current period"
    return (f"We found your {lumo.PLANS[plan['plan_code']]} plan{renew}. You can pause it for {plan_actions.PAUSE_DAYS} days, or cancel it {ends}. "
            "Open this ticket on Lumo and choose what you want under \"Your AI Pro plan\": nothing changes until you confirm it there, "
            f"and you can undo it for {plan_actions.UNDO_HOURS} hours. You can also do this at any time from your account page.\n\n{config.AUTO_REPLY_FOOTER}")
