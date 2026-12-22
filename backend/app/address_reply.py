"""BR-27 A4: the automatic reply to a request to change an order's delivery address. A fixed message, not written by the AI, that tells the
customer where to type the new address. The order is found by code and read through the ownership check; the AI never sees an address."""
from . import action_settings, address_actions, config, order_reply

ACTION = "address_change"
SHIPPED_WORDS = {"shipped": "shipped", "out_for_delivery": "out for delivery", "delivered": "delivered"}


def intent(t: dict) -> bool:
    """Tells whether the AI read this ticket as an address change request, whatever the switch says."""
    return t.get("action_intent") == ACTION


def applies(t: dict) -> bool:
    """Tells whether this ticket takes the address change path: that intent and the lead's switch for it on."""
    return intent(t) and action_settings.is_enabled(ACTION)


def lookup(t: dict) -> tuple[list[dict], dict | None]:
    """Finds the ticket customer's order the way the order status path does (named number or the only order, ownership checked, audited)
    and allows only an order that is placed or packed: after shipping a person handles it. Returns the check rows and the order or None."""
    rows, order = order_reply.lookup(t)
    if order is None:
        return rows, None
    if order["status"] not in address_actions.CHANGEABLE:
        why = SHIPPED_WORDS.get(order["status"], order["status"])
        return [*rows, {"key": "address_state", "passed": False, "text": f"Not sent automatically: the order is already {why}, so a person handles an address change"}], None
    return [*rows, {"key": "address_state", "passed": True, "text": "The order has not shipped, so its address can still be changed"}], order


def text(order: dict) -> str:
    """Returns the full fixed reply: the order and its state, where to type the new address (not in the ticket), the password and undo rules, then the footer."""
    state = order_reply.STATUS_WORDS[order["status"]]
    return (f"We found order {order['order_number']}, which is {state}. While an order has not shipped you can change its delivery address yourself. "
            "Open this ticket on Lumo and choose \"Change delivery address\": type the new address in that form (please don't write it in this ticket) "
            f"and confirm with your password. Nothing changes until you do, and you can undo it for {address_actions.UNDO_HOURS} hours. "
            f"You can also do this from your Orders page.\n\n{config.AUTO_REPLY_FOOTER}")
