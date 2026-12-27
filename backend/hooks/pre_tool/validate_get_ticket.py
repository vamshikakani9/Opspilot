"""Let get_ticket read only tickets that belong to the same customer as the ticket being drafted."""
from app import history
from hooks.context import current_ticket


def hook(tool, tool_input):
    from .. import HookBlocked
    try:
        other = int(tool_input.get("ticket_id"))
    except (TypeError, ValueError):
        raise HookBlocked("ticket_id must be a whole number") from None
    current = current_ticket.get()
    if current is None or not history.same_customer(current, other):
        raise HookBlocked(f"ticket {other} is not one of this customer's tickets; use ids from get_customer_history")
    return {**tool_input, "ticket_id": other}
