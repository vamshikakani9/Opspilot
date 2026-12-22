"""Mock Lumo business data (BR-27): orders, the AI Pro plan and invoices, read by customer id only.

Every function takes the customer's id and filters by it in SQL, so another customer's order is simply "not found".
The shipping address is never selected here: it is not returned by the API and never reaches the AI.
"""
import re
from datetime import UTC, datetime, timedelta

from . import db

ORDER_NUMBER = re.compile(r"^LUMO-(\d{5})$", re.IGNORECASE)
ORDER_IN_TEXT = re.compile(r"\bLUMO-\d{5}\b", re.IGNORECASE)
PLANS = {"ai_pro_monthly": "Lumo AI Pro, monthly", "ai_pro_yearly": "Lumo AI Pro, yearly"}
# the fields of an order a customer's page or the AI may see: no address, no customer id, no price
ORDER_FIELDS = "order_number, items, status, carrier, tracking_number, shipped_at, estimated_delivery, delivered_at, created_at"


def _iso(value) -> str | None:
    """Formats a date or time as ISO text (a time is marked UTC); None stays None."""
    if value is None:
        return None
    return value.isoformat() + ("Z" if isinstance(value, datetime) else "")


def _order_view(row: dict) -> dict:
    """Builds the safe order shape from a row selected with ORDER_FIELDS."""
    return {"order_number": row["order_number"], "items": row["items"], "status": row["status"], "carrier": row["carrier"],
            "tracking_number": row["tracking_number"], "shipped_at": _iso(row["shipped_at"]),
            "estimated_delivery": _iso(row["estimated_delivery"]), "delivered_at": _iso(row["delivered_at"]), "created_at": _iso(row["created_at"])}


def order_numbers_in(text: str) -> list[str]:
    """Returns the distinct LUMO-##### order numbers written in a text, upper-cased, in the order they appear."""
    return list(dict.fromkeys(m.upper() for m in ORDER_IN_TEXT.findall(text or "")))


def get_order_status(customer_id: int, order_number: str, actor: str, ticket_id: int | None = None) -> dict:
    """Looks up one of this customer's orders and returns its safe fields, or {"found": False} with no detail when the
    number is malformed, unknown or someone else's (the three cases are indistinguishable). Every lookup is audited."""
    number = (order_number or "").strip().upper()
    row = None
    if ORDER_NUMBER.match(number):
        rows = db.query(f"SELECT {ORDER_FIELDS} FROM orders WHERE order_number = ? AND customer_id = ?", (number, customer_id))
        row = rows[0] if rows else None
    db.audit(actor, "order_lookup", f"order={number[:12]} found={row is not None}", ticket_id=ticket_id,
             outcome=f"Order looked up: {number[:12]} · {row['status']}" if row else f"Order looked up: {number[:12]} · not found")
    return {"found": True, **_order_view(row)} if row else {"found": False}


def list_orders(customer_id: int) -> list[dict]:
    """Returns the customer's orders, newest first, in the safe shape."""
    rows = db.query(f"SELECT {ORDER_FIELDS} FROM orders WHERE customer_id = ? ORDER BY created_at DESC, id DESC", (customer_id,))
    return [_order_view(r) for r in rows]


def get_plan(customer_id: int) -> dict | None:
    """Returns the customer's latest AI Pro plan (label, status, renewal and pause dates), or None when they have none."""
    rows = db.query("SELECT TOP 1 plan_code, status, renews_at, paused_until FROM subscriptions WHERE customer_id = ? ORDER BY id DESC", (customer_id,))
    if not rows:
        return None
    r = rows[0]
    return {"plan": r["plan_code"], "plan_label": PLANS[r["plan_code"]], "status": r["status"], "renews_at": _iso(r["renews_at"]), "paused_until": _iso(r["paused_until"])}


def list_invoices(customer_id: int) -> list[dict]:
    """Returns the customer's invoices, newest first: number, what it is for, amount and date."""
    rows = db.query("SELECT invoice_number, order_number, description, amount, issued_at FROM invoices WHERE customer_id = ? "
                    "ORDER BY issued_at DESC, id DESC", (customer_id,))
    return [{"invoice_number": r["invoice_number"], "order_number": r["order_number"], "description": r["description"],
             "amount": float(r["amount"]), "issued_at": _iso(r["issued_at"])} for r in rows]


def create_sample_data(customer_id: int) -> None:
    """Gives a new customer one packed order, one active AI Pro plan and two invoices, so a fresh account can demo every action.
    Only called in development; skipped when the customer already has orders (safe to run twice)."""
    if db.query("SELECT 1 AS x FROM orders WHERE customer_id = ?", (customer_id,)):
        return
    soon = (datetime.now(UTC) + timedelta(days=5)).date()
    renews = (datetime.now(UTC) + timedelta(days=30)).date()
    order = db.execute("INSERT orders (customer_id, items, total, status, shipping_address, estimated_delivery) VALUES (?,?,?,?,?,?)",
                       (customer_id, "Lumo Glasses (clear lenses)", 349, "packed", "12 Sample Street, Springfield", soon))
    number = db.query("SELECT order_number FROM orders WHERE id = ?", (order,))[0]["order_number"]
    sub = db.execute("INSERT subscriptions (customer_id, plan_code, status, renews_at) VALUES (?,?,?,?)", (customer_id, "ai_pro_monthly", "active", renews))
    db.execute("INSERT invoices (customer_id, order_number, description, amount) VALUES (?,?,?,?)", (customer_id, number, "Lumo Glasses (clear lenses)", 349))
    db.execute("INSERT invoices (customer_id, subscription_id, description, amount) VALUES (?,?,?,?)", (customer_id, sub, "Lumo AI Pro, monthly", 9))
