"""Phase A2, action 1: the warranty lookup. A fixed reply, not written by the AI, built from the customer's own orders.

Code finds the orders through the ownership check and works out every date (delivery date plus one year); the AI never words a date.
A lookup is read-only: it changes no order, moves no money and sends nothing. Anything unusual (a lost or returned order, an ended
warranty, no order, too many orders) goes to a person, with the reason in words. The same code answers a ticket and the live chat.
"""
import re
from datetime import UTC, date, datetime

from . import action_settings, config, db, lumo, order_reply

ACTION = "warranty_lookup"
ACTOR = "auto_reply"
WARRANTY_YEARS = 1
MAX_ORDERS = 5   # more orders than this are not listed in a reply: a person helps
NOT_DELIVERED = ("placed", "packed", "shipped", "out_for_delivery", "delayed")
# Wording that means the glasses were damaged rather than faulty; the reply then adds the warranty article's "a person looks at it" sentence.
DAMAGE = re.compile(r"\b(water|wet|rain|splash\w*|spill\w*|swim\w*|shower\w*|drop|dropped|dropping|crack\w*|broke|broken|smash\w*|accident\w*|damag\w*|scratch\w*)\b", re.I)
DAMAGE_NOTE = "Damage from drops or from water is a different case from a fault. Tell us what happened and a person will look at it."
NO_ORDER_CHAT = "I couldn't find an order on your account, so I can't check a warranty here. If you think that is a mistake, tap Create a ticket and our team can look into it."


def intent(t: dict) -> bool:
    """Tells whether the AI read this ticket as a warranty question, whatever the switch says."""
    return t.get("action_intent") == ACTION


def applies(t: dict) -> bool:
    """Tells whether this ticket takes the warranty path: that intent and the lead's switch for it on."""
    return intent(t) and action_settings.is_enabled(ACTION)


def _row(key: str, passed: bool, text: str) -> dict:
    """Builds one check row in the same shape as the other auto-reply checks."""
    return {"key": key, "passed": passed, "text": text}


def _day(value: str) -> date:
    """Reads an ISO date or time (a trailing Z is allowed) as a calendar date."""
    return datetime.fromisoformat(value.rstrip("Z")).date()


def warranty_until(delivered_at: str) -> date:
    """Returns the last day of the warranty: the delivery date plus one year (29 February becomes 28 February in a year without one)."""
    d = _day(delivered_at)
    try:
        return d.replace(year=d.year + WARRANTY_YEARS)
    except ValueError:
        return d.replace(year=d.year + WARRANTY_YEARS, day=28)


def order_extras(orders: list[dict]) -> list[dict]:
    """Adds to each order of the Orders page the last day of its warranty (an ISO date) when it was delivered, else None; the page shows it as "Warranty until"."""
    return [{**o, "warranty_until": warranty_until(o["delivered_at"]).isoformat() if o["status"] == "delivered" and o["delivered_at"] else None} for o in orders]


def _long(d: date) -> str:
    """Formats a date as "5 January 2027", the one form a reply may use."""
    return order_reply.fmt_date(d.isoformat())


def _line(o: dict) -> str:
    """Words the warranty of one order from stored dates only: delivered, or not delivered yet (the warranty starts on delivery)."""
    n, years = o["order_number"], f"{WARRANTY_YEARS}-year"
    if o["status"] == "delivered" and o["delivered_at"]:
        return (f"Your Lumo glasses from order {n} were delivered on {_long(_day(o['delivered_at']))}; the {years} limited warranty "
                f"covers manufacturing faults until {_long(warranty_until(o['delivered_at']))}.")
    expected = f" (expected {_long(_day(o['estimated_delivery']))})" if o["estimated_delivery"] and o["status"] != "delayed" else ""
    return f"Your Lumo glasses from order {n} have not been delivered yet. The {years} limited warranty starts on delivery{expected}."


def body(orders: list[dict], damage: bool) -> str:
    """Builds the fixed reply (without the footer): one sentence for a single order, a list for several, plus the damage note when it applies."""
    lines = [_line(o) for o in orders]
    text = lines[0] if len(lines) == 1 else "Here is the warranty for each of your orders:\n" + "\n".join(f"- {x}" for x in lines)
    return f"{text}\n\n{DAMAGE_NOTE}" if damage else text


def text(result: dict) -> str:
    """Returns the full ticket reply: the fixed body, then the footer every automatic reply ends with."""
    return f"{result['body']}\n\n{config.AUTO_REPLY_FOOTER}"


def evaluate(customer_id: int | None, message: str, actor: str, ticket_id: int | None = None, today: date | None = None) -> tuple[list[dict], dict | None, str]:
    """Finds the orders a message is about (the ones it names, else every order on the account), reads them through the ownership
    check and applies the always-a-person rules. Returns (check rows in words, {"body", "orders"} or None, a short reason for chat).
    Every read is audited; nothing is changed."""
    today = today or datetime.now(UTC).date()
    if customer_id is None:
        return [_row("warranty", False, "Not sent automatically: the ticket is not linked to a customer account")], None, "no account"
    named = lumo.order_numbers_in(message)
    if named:
        found = [lumo.get_order_status(customer_id, n, actor, ticket_id=ticket_id) for n in named]
        if not all(f["found"] for f in found):
            return [_row("warranty", False, "Not sent automatically: an order named in the message was not found for this customer")], None, "order not found"
        orders = [{k: v for k, v in f.items() if k != "found"} for f in found]
    else:
        orders = lumo.list_orders(customer_id)
        db.audit(actor, "warranty_lookup", f"ticket={ticket_id} orders_on_account={len(orders)}", ticket_id=ticket_id,
                 outcome=f"Orders on the account counted for a warranty question: {len(orders)}")
    if not orders:
        return [_row("warranty", False, "Not sent automatically: the account has no order")], None, "no order"
    if len(orders) > MAX_ORDERS:
        return [_row("warranty", False, f"Not sent automatically: the account has more than {MAX_ORDERS} orders, so a person helps")], None, "too many orders"
    odd = next((o for o in orders if o["status"] in ("lost", "returned") or (o["status"] == "delivered" and not o["delivered_at"])), None)
    if odd:
        word = "lost in transit" if odd["status"] == "lost" else odd["status"] if odd["status"] == "returned" else "missing a delivery date"
        return [_row("warranty", False, f"Not sent automatically: order {odd['order_number']} is {word}, so a person handles it")], None, "order needs a person"
    ended = next((o for o in orders if o["status"] == "delivered" and warranty_until(o["delivered_at"]) < today), None)
    if ended:
        return ([_row("warranty", True, f"Warranty looked up for {len(orders)} order(s)"),
                 _row("warranty_period", False, f"Not sent automatically: the warranty of order {ended['order_number']} has ended, so a person replies")], None, "warranty ended")
    damage = bool(DAMAGE.search(message))
    db.audit(actor, "warranty_lookup", f"ticket={ticket_id} orders={','.join(o['order_number'] for o in orders)} damage_words={damage}", ticket_id=ticket_id,
             outcome=f"Warranty looked up: {len(orders)} order(s)" + (" · mentions damage, so the reply says a person looks at it" if damage else ""))
    return ([_row("warranty", True, f"Warranty looked up for {len(orders)} order(s): {', '.join(o['order_number'] for o in orders)}"),
             _row("warranty_period", True, "Every warranty is still running or has not started" + (" · the message mentions damage" if damage else ""))],
            {"body": body(orders, damage), "orders": [o["order_number"] for o in orders], "damage": damage}, "")


def lookup(t: dict) -> tuple[list[dict], dict | None]:
    """The ticket path: runs the lookup for the ticket's own customer from the ticket text. Returns the check rows and the result, or None."""
    rows, result, _ = evaluate(t["customer_user_id"], f"{t['subject']}\n{t['body']}", ACTOR, ticket_id=t["id"])
    return rows, result
