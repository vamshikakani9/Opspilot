"""BR-27 A6: the order status path of the automatic reply.

Code, not the AI, finds the order number, checks that the order belongs to the ticket's customer and reads it (lumo.get_order_status,
audited). The AI then only words a reply from those stored facts. Anything unclear, unowned or out of the ordinary goes to a person,
with the reason in words. Order status is a read: nothing here changes data or sends anything.
"""
from datetime import datetime

from . import action_settings, db, lumo

ACTOR = "auto_reply"
# What the customer can be told about each status; the other statuses (delayed, lost, returned) always go to a person.
STATUS_WORDS = {"placed": "placed, not packed yet", "packed": "packed, not shipped yet", "shipped": "shipped and on its way",
                "out_for_delivery": "out for delivery today", "delivered": "delivered"}
PERSON_WORDS = {"delayed": "delayed", "lost": "lost in transit", "returned": "returned"}


def intent(t: dict) -> bool:
    """Tells whether the AI read this ticket as an order status question, whatever the switch says."""
    return t.get("action_intent") == "order_status"


def applies(t: dict) -> bool:
    """Tells whether this ticket takes the order status path: that intent and the lead's switch for it on."""
    return intent(t) and action_settings.is_enabled("order_status")


def fmt_date(iso: str | None) -> str | None:
    """Formats an ISO date or time as "5 January 2027" (the one form a reply may use); None stays None."""
    if not iso:
        return None
    d = datetime.fromisoformat(iso.rstrip("Z"))
    return f"{d.day} {d:%B %Y}"


def _row(key: str, passed: bool, text: str) -> dict:
    """Builds one check row in the same shape as the other auto-reply checks."""
    return {"key": key, "passed": passed, "text": text}


def lookup(t: dict) -> tuple[list[dict], dict | None]:
    """Finds the order this ticket is about, reads it through the ownership check and applies the always-a-person rules.
    Returns the check rows (all in words) and the order when every rule passed, else None. Every read is audited."""
    cid, tid = t["customer_user_id"], t["id"]
    named = lumo.order_numbers_in(f"{t['subject']}\n{t['body']}")
    if cid is None:
        return [_row("order", False, "Not sent automatically: the ticket is not linked to a customer account")], None
    if len(named) > 1:
        return [_row("order", False, "Not sent automatically: the customer names more than one order")], None
    if named:
        number = named[0]
    else:
        n = db.query("SELECT COUNT(*) AS n FROM orders WHERE customer_id = ?", (cid,))[0]["n"]
        db.audit(ACTOR, "order_lookup", f"ticket={tid} orders_on_account={n}", ticket_id=tid, outcome=f"Orders on the account counted: {n}")
        if n != 1:
            why = "the account has no order" if n == 0 else "the account has several orders and the ticket names none"
            return [_row("order", False, f"Not sent automatically: {why}")], None
        number = db.query("SELECT order_number FROM orders WHERE customer_id = ?", (cid,))[0]["order_number"]
    found = lumo.get_order_status(cid, number, ACTOR, ticket_id=tid)
    if not found["found"]:
        return [_row("order", False, "Not sent automatically: the order was not found for this customer")], None
    line = f"Order looked up: {found['order_number']} · {found['status']}"
    if found["status"] in PERSON_WORDS:
        return [_row("order", True, line), _row("order_state", False, f"Not sent automatically: the order is {PERSON_WORDS[found['status']]}, so a person handles it")], None
    return [_row("order", True, line), _row("order_state", True, f"The order is {STATUS_WORDS[found['status']]}")], found


def facts_document(order: dict) -> dict:
    """Turns the order into the numbered source the AI writes from: plain facts, dates in the one allowed form, no address or price."""
    lines = [f"Order number: {order['order_number']}", f"Items: {order['items']}", f"Status: {order['status']} ({STATUS_WORDS[order['status']]})"]
    for label, key in (("Carrier", "carrier"), ("Tracking number", "tracking_number")):
        if order[key]:
            lines.append(f"{label}: {order[key]}")
    for label, key in (("Shipped on", "shipped_at"), ("Expected delivery date", "estimated_delivery"), ("Delivered on", "delivered_at")):
        if order[key]:
            lines.append(f"{label}: {fmt_date(order[key])}")
    return {"id": None, "title": f"Your order {order['order_number']}", "content": "\n".join(lines)}


def allowed_dates(order: dict) -> list[str]:
    """Returns the dates a reply may state: exactly the ones written in the order facts."""
    return [d for d in (fmt_date(order[k]) for k in ("shipped_at", "estimated_delivery", "delivered_at")) if d]
