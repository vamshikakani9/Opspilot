"""BR-27 A4: change the delivery address of an order that has not shipped. Only the customer, with their password, changes it.

The new address is typed into a Lumo form and written straight to the customer's own order. It never goes through the AI, a ticket
reply, the audit log, an email or any read API (the order lists never select it). Two ways in, one set of rules: an offer on a ticket
(a `pending_actions` row) or the Orders page. Undo for 24 hours restores the previous address."""
import json
import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import auth, db, lifecycle, lumo, outbox

CHANGEABLE = ("placed", "packed")
UNDO_HOURS = 24
PROPOSAL_DAYS = 7
PER_ORDER_LIMIT = 2           # address changes one order may have (an undone one counts)
PER_DAY_LIMIT = 3             # address changes one customer may make per UTC day
MAX_TOTAL = 400
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_LINK = re.compile(r"https?:|www\.|<|>|@", re.I)
CUSTOMER = Depends(auth.require_customer)
router = APIRouter(prefix="/api/portal", tags=["portal"])


class AddressIn(BaseModel):
    """The address form: the new address parts and the customer's current password (re-entered to confirm)."""
    line1: str = Field(max_length=200)
    line2: str = Field(default="", max_length=200)
    city: str = Field(max_length=200)
    postcode: str = Field(max_length=50)
    country: str = Field(max_length=200)
    password: str = Field(max_length=auth.MAX_PASSWORD)


def format_address(body: AddressIn) -> str:
    """Checks the parts (required, short, no control characters, links or tags) and joins them into the one stored line; 422 otherwise."""
    parts = {"line1": ("Address line 1", body.line1, 100), "line2": ("Address line 2", body.line2, 100), "city": ("City", body.city, 60),
             "postcode": ("Postcode", body.postcode, 20), "country": ("Country", body.country, 60)}
    clean = []
    for key, (label, raw, longest) in parts.items():
        value = " ".join(raw.split())
        if not value and key != "line2":
            raise HTTPException(422, f"Enter the {label.lower()}.")
        if len(value) > longest:
            raise HTTPException(422, f"{label} is too long (at most {longest} characters).")
        if _CONTROL.search(raw.replace("\n", " ").replace("\t", " ")) or _LINK.search(value):
            raise HTTPException(422, f"{label} has characters we can't accept.")
        if value:
            clean.append(value)
    text = ", ".join(clean)
    if len(text) > MAX_TOTAL:
        raise HTTPException(422, "That address is too long.")
    return text


def propose(ticket_id: int, customer_id: int, order_number: str) -> int:
    """Records an offer to change an order's address on a ticket (status proposed). Only the order number is stored, never an address."""
    aid = db.execute("INSERT pending_actions (ticket_id, customer_id, kind, params, status) VALUES (?,?, 'change_address', ?, 'proposed')",
                     (ticket_id, customer_id, json.dumps({"order_number": order_number})))
    db.audit("auto_reply", "address_action_proposed", f"action={aid} order={order_number}", ticket_id=ticket_id,
             outcome="Offer to change the delivery address recorded; only the customer can confirm it")
    return aid


def _params(row: dict) -> dict:
    """Reads an action's stored parameters; anything unreadable counts as empty."""
    try:
        return json.loads(row["params"] or "{}")
    except ValueError:
        return {}


def _one(aid: int, customer_id: int) -> dict:
    """Loads one address action of this customer, with whether it is still undoable and whether its offer went stale; anything else is a 404."""
    rows = db.query("SELECT *, CASE WHEN undo_until > SYSUTCDATETIME() THEN 1 ELSE 0 END AS in_undo_window, "
                    "CASE WHEN proposed_at < DATEADD(DAY, ?, SYSUTCDATETIME()) THEN 1 ELSE 0 END AS stale "
                    "FROM pending_actions WHERE id = ? AND customer_id = ? AND kind = 'change_address'", (-PROPOSAL_DAYS, aid, customer_id))
    if not rows:
        raise HTTPException(404, "not found")
    return rows[0]


def _password_ok(user: dict, password: str) -> None:
    """Checks the customer's current password before an address is changed; 5 wrong tries in 5 minutes lock this step (429), a wrong one is a 403."""
    key = f"addrpw:{user['id']}"
    wait = auth._lock_remaining(key)
    if wait:
        raise HTTPException(429, "Too many wrong passwords. Please try again in a few minutes.", headers={"Retry-After": str(wait)})
    stored = db.query("SELECT password_hash FROM users WHERE id=?", (user["id"],))[0]["password_hash"]
    if not (password and auth._verify(password, stored)):
        db.execute("INSERT login_attempts (username, succeeded) VALUES (?, 0)", (key,))
        db.audit(user["username"], "address_password_failed", "wrong password when changing an address", outcome="Refused")
        raise HTTPException(403, "That password is not correct.")
    db.execute("DELETE FROM login_attempts WHERE username=?", (key,))


def _order(customer_id: int, order_number: str) -> dict | None:
    """Reads this customer's own order (number and status only); None when it is not theirs or does not exist."""
    rows = db.query("SELECT order_number, status FROM orders WHERE order_number=? AND customer_id=?", ((order_number or "").upper(), customer_id))
    return rows[0] if rows else None


def _changes(customer_id: int, order_number: str) -> int:
    """Counts the address changes this order has had (confirmed or undone)."""
    return db.query("SELECT COUNT(*) AS n FROM pending_actions WHERE customer_id=? AND kind='change_address' AND status IN ('confirmed','undone') "
                    "AND JSON_VALUE(params, '$.order_number') = ?", (customer_id, order_number))[0]["n"]


def _check_limits(customer_id: int, order_number: str) -> None:
    """Refuses a change when the order already had its two, or the customer already made three today."""
    if _changes(customer_id, order_number) >= PER_ORDER_LIMIT:
        raise HTTPException(409, "The address of this order has already been changed twice. Please contact support.")
    today = db.query("SELECT COUNT(*) AS n FROM pending_actions WHERE customer_id=? AND kind='change_address' AND status IN ('confirmed','undone') "
                     "AND decided_at >= CAST(CAST(SYSUTCDATETIME() AS DATE) AS DATETIME2)", (customer_id,))[0]["n"]
    if today >= PER_DAY_LIMIT:
        raise HTTPException(429, "You have changed addresses several times today. Please try again tomorrow or contact support.")


def _apply(customer_id: int, order_number: str, address: str, action_id: int | None) -> bool:
    """Writes the new address to this customer's own order in one guarded UPDATE (only while it is placed or packed), keeping the old one for Undo.
    The earlier changes of the same order (not this action) can no longer be undone, because the stored old address is replaced."""
    ok = bool(db.query("UPDATE orders SET previous_shipping_address = ISNULL(shipping_address, N''), shipping_address = ? OUTPUT inserted.id AS id "
                       "WHERE order_number=? AND customer_id=? AND status IN ('placed','packed')", (address, order_number, customer_id)))
    if ok:
        db.execute("UPDATE pending_actions SET undo_until=NULL WHERE customer_id=? AND kind='change_address' AND status='confirmed' "
                   "AND id <> ? AND JSON_VALUE(params, '$.order_number') = ?", (customer_id, action_id or 0, order_number))
    return ok


def _notify(user: dict, subject: str, text: str) -> None:
    """Emails the customer that the address changed (never the address itself); a failed send never blocks the change."""
    email = db.query("SELECT email FROM users WHERE id=?", (user["id"],))[0]["email"]
    if not email:
        return
    try:
        outbox.deliver_notice("address_notice", email, subject, f"Hello {user['display_name']},\n\n{text}\n\nLumo support")
    except Exception:  # noqa: BLE001
        pass


def view(a: dict) -> dict:
    """The customer's shape of an address action: id, order, state and the undo deadline; never an address."""
    return {"id": a["id"], "order_number": _params(a).get("order_number"), "status": a["status"],
            "undo_until": lumo._iso(a["undo_until"]) if a["status"] == "confirmed" and a["in_undo_window"] else None}


def card_for_ticket(ticket_id: int, customer_id: int) -> dict | None:
    """Returns the address card for a customer's own ticket, or None. It appears only after the reply that offers it was sent."""
    if not db.query("SELECT 1 AS x FROM tickets WHERE id=? AND customer_user_id=? AND auto_reply_state='sent'", (ticket_id, customer_id)):
        return None
    rows = db.query("SELECT TOP 1 id FROM pending_actions WHERE ticket_id=? AND customer_id=? AND kind='change_address' ORDER BY id DESC", (ticket_id, customer_id))
    if not rows:
        return None
    a = _one(rows[0]["id"], customer_id)
    status = "expired" if a["status"] == "proposed" and a["stale"] else a["status"]
    order = _order(customer_id, _params(a).get("order_number"))
    can = status == "proposed" and bool(order) and order["status"] in CHANGEABLE and _changes(customer_id, order["order_number"]) < PER_ORDER_LIMIT
    return {**view({**a, "status": status}), "can_confirm": can, "order_status": order["status"] if order else None}


def order_extras(customer_id: int, orders: list[dict]) -> list[dict]:
    """Adds to each order of the Orders page whether its address can be changed now and the change still undoable; still never an address."""
    undo = {_params(r).get("order_number"): r for r in db.query(
        "SELECT id, params, undo_until, status, 1 AS in_undo_window FROM pending_actions WHERE customer_id=? AND kind='change_address' AND status='confirmed' "
        "AND undo_until > SYSUTCDATETIME() ORDER BY id", (customer_id,))}
    return [{**o, "can_change_address": o["status"] in CHANGEABLE and _changes(customer_id, o["order_number"]) < PER_ORDER_LIMIT,
             "address_undo": ({"id": undo[o["order_number"]]["id"], "undo_until": lumo._iso(undo[o["order_number"]]["undo_until"])} if o["order_number"] in undo else None)}
            for o in orders]


@router.post("/address-actions/{aid}/confirm")
def confirm(aid: int, body: AddressIn, user: dict = CUSTOMER):
    """Writes the typed address to the offered order after the customer re-enters their password. The offer is claimed in one UPDATE
    (works once) and the order is changed in one guarded UPDATE; if the order shipped meanwhile nothing is done."""
    a = _one(aid, user["id"])
    if a["status"] != "proposed":
        raise HTTPException(409, "This offer was already answered.")
    if a["stale"]:
        db.execute("UPDATE pending_actions SET status='expired', decided_at=SYSUTCDATETIME() WHERE id=? AND status='proposed'", (aid,))
        raise HTTPException(409, "This offer has expired. You can still change the address from your orders page.")
    number = _params(a).get("order_number")
    address = format_address(body)
    _password_ok(user, body.password)
    _check_limits(user["id"], number)
    if not db.query("UPDATE pending_actions SET status='confirmed', decided_at=SYSUTCDATETIME(), undo_until=DATEADD(HOUR, ?, SYSUTCDATETIME()) "
                    "OUTPUT inserted.id AS id WHERE id=? AND customer_id=? AND status='proposed'", (UNDO_HOURS, aid, user["id"])):
        raise HTTPException(409, "This offer was already answered.")
    if not number or not _apply(user["id"], number, address, aid):
        db.execute("UPDATE pending_actions SET status='expired', undo_until=NULL WHERE id=?", (aid,))
        db.audit(user["username"], "address_action_failed", f"action={aid} order={number}", ticket_id=a["ticket_id"], outcome="The order could no longer be changed, so nothing was done")
        raise HTTPException(409, "This order can no longer be changed because it has shipped or changed. Please contact support.")
    db.audit(user["username"], "address_action_confirmed", f"action={aid} order={number} (the address is not logged)", ticket_id=a["ticket_id"],
             outcome="Customer changed the delivery address")
    _notify(user, f"Delivery address changed for {number}", f"The delivery address of order {number} was changed. You can undo this for {UNDO_HOURS} hours from the Orders page. "
            "If this was not you, please contact support right away.")
    lifecycle.solve_by_action(a["ticket_id"], user["username"])
    return {"action": view(_one(aid, user["id"])), "message": f"The delivery address of {number} was updated."}


@router.post("/address-actions/{aid}/decline")
def decline(aid: int, user: dict = CUSTOMER):
    """Records that the customer does not want to change the address; the order is not touched."""
    a = _one(aid, user["id"])
    if not db.query("UPDATE pending_actions SET status='declined', decided_at=SYSUTCDATETIME() OUTPUT inserted.id AS id WHERE id=? AND customer_id=? AND status='proposed'", (aid, user["id"])):
        raise HTTPException(409, "This offer was already answered.")
    db.audit(user["username"], "address_action_declined", f"action={aid}", ticket_id=a["ticket_id"], outcome="Customer declined the offer")
    return {"action": view(_one(aid, user["id"]))}


@router.post("/address-actions/{aid}/undo")
def undo(aid: int, user: dict = CUSTOMER):
    """Restores the previous address within 24 hours, while the order has still not shipped; later or after shipping it refuses."""
    a = _one(aid, user["id"])
    number = _params(a).get("order_number")
    if a["status"] != "confirmed" or not a["in_undo_window"]:
        raise HTTPException(409, "This change can no longer be undone here. Please contact support.")
    if not db.query("UPDATE pending_actions SET status='undone', undo_until=NULL OUTPUT inserted.id AS id WHERE id=? AND customer_id=? AND status='confirmed'", (aid, user["id"])):
        raise HTTPException(409, "This change can no longer be undone here. Please contact support.")
    if not db.query("UPDATE orders SET shipping_address = NULLIF(previous_shipping_address, N''), previous_shipping_address = NULL OUTPUT inserted.id AS id "
                    "WHERE order_number=? AND customer_id=? AND status IN ('placed','packed') AND previous_shipping_address IS NOT NULL", (number, user["id"])):
        db.execute("UPDATE pending_actions SET status='confirmed', undo_until=? WHERE id=?", (a["undo_until"], aid))
        raise HTTPException(409, "This order can no longer be changed because it has shipped. Please contact support.")
    db.audit(user["username"], "address_action_undone", f"action={aid} order={number}", ticket_id=a["ticket_id"], outcome="Customer undid the change: the previous address is back")
    _notify(user, f"Delivery address restored for {number}", f"The delivery address of order {number} is back to what it was before.")
    return {"action": view(_one(aid, user["id"])), "message": f"The previous delivery address of {number} is back."}


@router.post("/orders/{order_number}/address", status_code=201)
def change_from_orders_page(order_number: str, body: AddressIn, user: dict = CUSTOMER):
    """Self-service from the Orders page: change the address of the customer's own unshipped order without a ticket. Same rules as an offer:
    password re-entered, owner-checked, one guarded UPDATE, audited without the address, undoable for 24 hours. The AI switch does not affect it."""
    order = _order(user["id"], order_number)
    if not order:
        raise HTTPException(404, "not found")
    address = format_address(body)
    _password_ok(user, body.password)
    _check_limits(user["id"], order["order_number"])
    aid = db.execute("INSERT pending_actions (ticket_id, customer_id, kind, params, status, decided_at, undo_until) VALUES (NULL,?, 'change_address', ?, 'confirmed', "
                     "SYSUTCDATETIME(), DATEADD(HOUR, ?, SYSUTCDATETIME()))", (user["id"], json.dumps({"order_number": order["order_number"], "self_service": True}), UNDO_HOURS))
    if order["status"] not in CHANGEABLE or not _apply(user["id"], order["order_number"], address, aid):
        db.execute("DELETE FROM pending_actions WHERE id=?", (aid,))
        raise HTTPException(409, "This order can no longer be changed because it has shipped. Please contact support.")
    db.audit(user["username"], "address_action_confirmed", f"action={aid} order={order['order_number']} self_service (the address is not logged)",
             outcome="Customer changed the delivery address (Orders page)")
    _notify(user, f"Delivery address changed for {order['order_number']}", f"The delivery address of order {order['order_number']} was changed. You can undo this for "
            f"{UNDO_HOURS} hours from the Orders page. If this was not you, please contact support right away.")
    return {"action": view(_one(aid, user["id"])), "message": f"The delivery address of {order['order_number']} was updated."}
