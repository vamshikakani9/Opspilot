"""BR-27 A5: resend a copy of one of the customer's own invoices. Only the customer's click sends it, and only to the email on their account.

Two ways in, one set of rules: an offer on a ticket (a `pending_actions` row) or the Account page. The address is never typed or taken from
a ticket, so an invoice can only go to the account owner. An email cannot be recalled, so there is no undo."""
import json
import re

from fastapi import APIRouter, Depends, HTTPException

from . import auth, db, lifecycle, lumo, outbox

PROPOSAL_DAYS = 7
PER_INVOICE_LIMIT = 3          # copies of one invoice per customer per UTC day
PER_DAY_LIMIT = 10             # copies of any invoice per customer per UTC day
INVOICE_IN_TEXT = re.compile(r"\bINV-\d{3,}\b", re.IGNORECASE)
CUSTOMER = Depends(auth.require_customer)
router = APIRouter(prefix="/api/portal", tags=["portal"])
_TODAY = "decided_at >= CAST(CAST(SYSUTCDATETIME() AS DATE) AS DATETIME2)"


def invoice_numbers_in(text: str) -> list[str]:
    """Returns the distinct INV-### invoice numbers written in a text, upper-cased, in the order they appear."""
    return list(dict.fromkeys(m.upper() for m in INVOICE_IN_TEXT.findall(text or "")))


def mask_email(email: str | None) -> str | None:
    """Hides most of an email address for display, such as "j***@example.com"; None when there is none."""
    if not email or "@" not in email:
        return None
    local, domain = email.rsplit("@", 1)
    return f"{local[:1]}***@{domain}"


def account_email(customer_id: int) -> str | None:
    """Reads the email on the customer's own account (the only address an invoice is ever sent to)."""
    rows = db.query("SELECT email FROM users WHERE id=?", (customer_id,))
    return (rows[0]["email"] or None) if rows else None


def get_invoice(customer_id: int, number: str) -> dict | None:
    """Reads one invoice by number for this customer only (SQL filters on the customer); None when unknown or someone else's."""
    rows = db.query("SELECT invoice_number, order_number, description, amount, issued_at FROM invoices WHERE invoice_number=? AND customer_id=?",
                    ((number or "").strip().upper(), customer_id))
    if not rows:
        return None
    r = rows[0]
    return {"invoice_number": r["invoice_number"], "order_number": r["order_number"], "description": r["description"],
            "amount": float(r["amount"]), "issued_at": lumo._iso(r["issued_at"])}


def propose(ticket_id: int, customer_id: int, invoice_number: str) -> int:
    """Records an offer to resend an invoice on a ticket (status proposed). Only the invoice number is stored."""
    aid = db.execute("INSERT pending_actions (ticket_id, customer_id, kind, params, status) VALUES (?,?, 'resend_invoice', ?, 'proposed')",
                     (ticket_id, customer_id, json.dumps({"invoice_number": invoice_number})))
    db.audit("auto_reply", "invoice_action_proposed", f"action={aid} invoice={invoice_number}", ticket_id=ticket_id,
             outcome="Offer to resend an invoice recorded; only the customer can confirm it")
    return aid


def _params(row: dict) -> dict:
    """Reads an action's stored parameters; anything unreadable counts as empty."""
    try:
        return json.loads(row["params"] or "{}")
    except ValueError:
        return {}


def _one(aid: int, customer_id: int) -> dict:
    """Loads one invoice action of this customer, with whether its offer went stale; anything else is a 404."""
    rows = db.query("SELECT *, CASE WHEN proposed_at < DATEADD(DAY, ?, SYSUTCDATETIME()) THEN 1 ELSE 0 END AS stale "
                    "FROM pending_actions WHERE id=? AND customer_id=? AND kind='resend_invoice'", (-PROPOSAL_DAYS, aid, customer_id))
    if not rows:
        raise HTTPException(404, "not found")
    return rows[0]


def _check_limits(customer_id: int, number: str) -> None:
    """Refuses a copy when this invoice was already sent three times today or the customer already had ten copies today (429)."""
    sent = "FROM pending_actions WHERE customer_id=? AND kind='resend_invoice' AND status='confirmed' AND " + _TODAY
    if db.query(f"SELECT COUNT(*) AS n {sent} AND JSON_VALUE(params, '$.invoice_number') = ?", (customer_id, number))[0]["n"] >= PER_INVOICE_LIMIT:
        raise HTTPException(429, "This invoice was already sent to you three times today. Please try again tomorrow.")
    if db.query(f"SELECT COUNT(*) AS n {sent}", (customer_id,))[0]["n"] >= PER_DAY_LIMIT:
        raise HTTPException(429, "You have asked for several invoice copies today. Please try again tomorrow.")


def _email_body(user: dict, inv: dict) -> str:
    """Builds the copy: number, date, what it is for and the amount, the same facts the Account page already shows."""
    order = f"\nOrder: {inv['order_number']}" if inv["order_number"] else ""
    return (f"Hello {user['display_name']},\n\nHere is a copy of your invoice.\n\nInvoice: {inv['invoice_number']}\nDate: {inv['issued_at'][:10]}\n"
            f"For: {inv['description']}{order}\nAmount: ${inv['amount']:.2f}\n\nLumo support")


def _send(user: dict, inv: dict, aid: int, ticket_id: int | None) -> str:
    """Emails the copy to the account email and audits it; a failed send reopens nothing, it frees the action and answers 502. Returns the masked email."""
    email = account_email(user["id"])
    try:
        outbox.deliver_notice("invoice_copy", email, f"Your Lumo invoice {inv['invoice_number']}", _email_body(user, inv))
    except Exception as e:  # noqa: BLE001
        db.execute("UPDATE pending_actions SET status='expired' WHERE id=?", (aid,))
        db.audit(user["username"], "invoice_send_failed", f"action={aid} invoice={inv['invoice_number']}", ticket_id=ticket_id, outcome=f"Not sent: {type(e).__name__}")
        raise HTTPException(502, "We couldn't send the email just now. Please try again later.") from None
    db.audit(user["username"], "invoice_resent", f"action={aid} invoice={inv['invoice_number']}", ticket_id=ticket_id,
             outcome="Customer asked for a copy of an invoice, sent to the account email")
    lifecycle.solve_by_action(ticket_id, user["username"])
    return mask_email(email)


def view(a: dict) -> dict:
    """The customer's shape of an invoice action: id, invoice number and state."""
    return {"id": a["id"], "invoice_number": _params(a).get("invoice_number"), "status": a["status"]}


def card_for_ticket(ticket_id: int, customer_id: int) -> dict | None:
    """Returns the invoice card for a customer's own ticket, or None. It appears only after the reply that offers it was sent."""
    if not db.query("SELECT 1 AS x FROM tickets WHERE id=? AND customer_user_id=? AND auto_reply_state='sent'", (ticket_id, customer_id)):
        return None
    rows = db.query("SELECT TOP 1 id FROM pending_actions WHERE ticket_id=? AND customer_id=? AND kind='resend_invoice' ORDER BY id DESC", (ticket_id, customer_id))
    if not rows:
        return None
    a = _one(rows[0]["id"], customer_id)
    status = "expired" if a["status"] == "proposed" and a["stale"] else a["status"]
    email = account_email(customer_id)
    can = status == "proposed" and bool(email) and get_invoice(customer_id, _params(a).get("invoice_number")) is not None
    return {**view({**a, "status": status}), "can_confirm": can, "email_hint": mask_email(email)}


def account_extras(customer_id: int) -> dict:
    """Returns the masked account email shown in the invoice confirm step; None when the account has no email, which hides the buttons."""
    return {"email_hint": mask_email(account_email(customer_id))}


@router.post("/invoice-actions/{aid}/confirm")
def confirm(aid: int, user: dict = CUSTOMER):
    """Sends the offered invoice to the account email. The offer is claimed in one UPDATE (works once); limits and expiry are checked first."""
    a = _one(aid, user["id"])
    if a["status"] != "proposed":
        raise HTTPException(409, "This offer was already answered.")
    if a["stale"]:
        db.execute("UPDATE pending_actions SET status='expired', decided_at=SYSUTCDATETIME() WHERE id=? AND status='proposed'", (aid,))
        raise HTTPException(409, "This offer has expired. You can still ask for a copy from your account page.")
    number = _params(a).get("invoice_number")
    inv = get_invoice(user["id"], number)
    if inv is None or not account_email(user["id"]):
        raise HTTPException(409, "We can't send this invoice. Please contact support.")
    _check_limits(user["id"], number)
    if not db.query("UPDATE pending_actions SET status='confirmed', decided_at=SYSUTCDATETIME() OUTPUT inserted.id AS id "
                    "WHERE id=? AND customer_id=? AND status='proposed'", (aid, user["id"])):
        raise HTTPException(409, "This offer was already answered.")
    hint = _send(user, inv, aid, a["ticket_id"])
    return {"action": view(_one(aid, user["id"])), "message": f"A copy of {number} was sent to {hint}."}


@router.post("/invoice-actions/{aid}/decline")
def decline(aid: int, user: dict = CUSTOMER):
    """Records that the customer does not want the invoice sent; nothing is sent."""
    a = _one(aid, user["id"])
    if not db.query("UPDATE pending_actions SET status='declined', decided_at=SYSUTCDATETIME() OUTPUT inserted.id AS id WHERE id=? AND customer_id=? AND status='proposed'", (aid, user["id"])):
        raise HTTPException(409, "This offer was already answered.")
    db.audit(user["username"], "invoice_action_declined", f"action={aid}", ticket_id=a["ticket_id"], outcome="Customer declined the offer")
    return {"action": view(_one(aid, user["id"]))}


@router.post("/invoices/{invoice_number}/send", status_code=201)
def send_from_account(invoice_number: str, user: dict = CUSTOMER):
    """Self-service from the Account page: email a copy of the customer's own invoice to their account email without a ticket.
    Same limits and audit as an offer; the AI switch does not affect it. Another customer's invoice is a 404."""
    inv = get_invoice(user["id"], invoice_number)
    if inv is None:
        raise HTTPException(404, "not found")
    if not account_email(user["id"]):
        raise HTTPException(409, "There is no email address on your account, so we can't send this. Please contact support.")
    _check_limits(user["id"], inv["invoice_number"])
    aid = db.execute("INSERT pending_actions (ticket_id, customer_id, kind, params, status, decided_at) VALUES (NULL,?, 'resend_invoice', ?, 'confirmed', SYSUTCDATETIME())",
                     (user["id"], json.dumps({"invoice_number": inv["invoice_number"], "self_service": True})))
    hint = _send(user, inv, aid, None)
    return {"action": view(_one(aid, user["id"])), "message": f"A copy of {inv['invoice_number']} was sent to {hint}."}
