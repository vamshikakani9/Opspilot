"""BR-27 A5: the automatic reply to a request to resend an invoice. A fixed message, not written by the AI, that points to the confirm button.
The invoice is found by code through the ownership check; the copy itself is sent only when the customer confirms on Lumo."""
import re

from . import action_settings, config, db, invoice_actions, lumo

ACTION = "invoice_resend"
ACTOR = "auto_reply"
# Wording that means the invoice itself is in question (amount, tax, details), not just a lost copy: a person handles it.
PERSON_WORDS = re.compile(r"\b(vat|tax|gst|wrong|incorrect|mistake|error|duplicate|payment|paid|declined|company name|billing address|vat number|tax id)\b", re.I)


def intent(t: dict) -> bool:
    """Tells whether the AI read this ticket as an invoice resend request, whatever the switch says."""
    return t.get("action_intent") == ACTION


def applies(t: dict) -> bool:
    """Tells whether this ticket takes the invoice path: that intent and the lead's switch for it on."""
    return intent(t) and action_settings.is_enabled(ACTION)


def _row(key: str, passed: bool, text: str) -> dict:
    """Builds one check row in the same shape as the other auto-reply checks."""
    return {"key": key, "passed": passed, "text": text}


def lookup(t: dict) -> tuple[list[dict], dict | None]:
    """Finds the invoice this ticket is about (INV- number, else the one order named, else the account's only invoice), reads it through the ownership check
    and applies the always-a-person rules. Returns the check rows (in words) and the invoice, or None. Every read is audited."""
    cid, tid = t["customer_user_id"], t["id"]
    text = f"{t['subject']}\n{t['body']}"
    if cid is None:
        return [_row("invoice", False, "Not sent automatically: the ticket is not linked to a customer account")], None
    hit = PERSON_WORDS.search(text)
    if hit:
        return [_row("invoice", False, f"Not sent automatically: the ticket mentions \"{hit.group(0).lower()}\", so a person looks at the invoice")], None
    numbers, orders = invoice_actions.invoice_numbers_in(text), None
    if len(numbers) > 1:
        return [_row("invoice", False, "Not sent automatically: the customer names more than one invoice")], None
    if numbers:
        number = numbers[0]
    else:
        orders = lumo.order_numbers_in(text)
        if len(orders) > 1:
            return [_row("invoice", False, "Not sent automatically: the customer names more than one order")], None
        if orders:
            rows = db.query("SELECT invoice_number FROM invoices WHERE customer_id=? AND order_number=?", (cid, orders[0]))
        else:
            rows = db.query("SELECT invoice_number FROM invoices WHERE customer_id=?", (cid,))
        db.audit(ACTOR, "invoice_lookup", f"ticket={tid} invoices_found={len(rows)}", ticket_id=tid, outcome=f"Invoices counted: {len(rows)}")
        if len(rows) != 1:
            why = "no invoice was found" if not rows else "several invoices match and the ticket names none"
            return [_row("invoice", False, f"Not sent automatically: {why}")], None
        number = rows[0]["invoice_number"]
    inv = invoice_actions.get_invoice(cid, number)
    db.audit(ACTOR, "invoice_lookup", f"ticket={tid} found={inv is not None}", ticket_id=tid, outcome="Invoice looked up for the ticket's customer")
    if inv is None:
        return [_row("invoice", False, "Not sent automatically: the invoice was not found for this customer")], None
    if not invoice_actions.account_email(cid):
        return [_row("invoice", True, f"Invoice looked up: {inv['invoice_number']}"), _row("invoice_email", False, "Not sent automatically: the account has no email address")], None
    return [_row("invoice", True, f"Invoice looked up: {inv['invoice_number']}"), _row("invoice_email", True, "The account has an email address to send the copy to")], inv


def text(inv: dict) -> str:
    """Returns the full fixed reply: the invoice and its date, that a copy goes only to the account email after the customer confirms on Lumo, then the footer."""
    return (f"We found invoice {inv['invoice_number']}, dated {inv['issued_at'][:10]}. We can email you a copy at the address on your account. "
            "Open this ticket on Lumo and choose \"Send me a copy\" to confirm; nothing is sent until you do, and it only ever goes to the email on your account. "
            f"You can also do this from your Account page.\n\n{config.AUTO_REPLY_FOOTER}")
