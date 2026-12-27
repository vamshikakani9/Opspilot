"""Outbound delivery of approved replies.

Transport is chosen by OUTBOUND_TRANSPORT (default "mock"). The mock transport
records the message in the `outbox` table and sends nothing over the network, so
the full approve -> deliver flow works locally. Add a real transport (e.g. SMTP)
by registering a function in TRANSPORTS that raises on failure.
"""
import os

from . import db


def _mock(to_email: str, subject: str, body: str) -> None:
    return None  # recorded in the outbox table by deliver(); nothing leaves the machine


TRANSPORTS = {"mock": _mock}


def deliver(reply: dict, ticket: dict) -> int:
    """Send an approved reply. Returns the outbox row id; raises if the transport fails."""
    name = os.getenv("OUTBOUND_TRANSPORT", "mock")
    transport = TRANSPORTS.get(name)
    if transport is None:
        raise RuntimeError(f"unknown OUTBOUND_TRANSPORT '{name}'")
    subject = f"Re: {ticket['subject']}"
    try:
        transport(ticket["customer_email"], subject, reply["draft"])
        status, error = "delivered", None
    except Exception as e:  # record the failure, then let the caller decide
        status, error = "failed", f"{type(e).__name__}: {e}"[:500]
    oid = db.execute(
        "INSERT outbox (reply_id, ticket_id, to_email, subject, body, transport, status, error) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (reply["id"], ticket["id"], ticket["customer_email"], subject, reply["draft"], name, status, error))
    if status == "failed":
        raise RuntimeError(f"delivery failed: {error}")
    return oid


def deliver_notice(kind: str, to_email: str, subject: str, body: str, stored_body: str | None = None) -> int:
    """Sends a notice that is not a reply (for example the password reset email) and records it in the outbox with its kind.
    Only the routes a customer clicks may call it (a test pins that); stored_body lets the record hide a secret link."""
    name = os.getenv("OUTBOUND_TRANSPORT", "mock")
    transport = TRANSPORTS.get(name)
    if transport is None:
        raise RuntimeError(f"unknown OUTBOUND_TRANSPORT '{name}'")
    try:
        transport(to_email, subject, body)
        status, error = "delivered", None
    except Exception as e:  # record the failure, then let the caller decide
        status, error = "failed", f"{type(e).__name__}: {e}"[:500]
    oid = db.execute(
        "INSERT outbox (reply_id, ticket_id, to_email, subject, body, transport, status, error, kind) VALUES (NULL,NULL,?,?,?,?,?,?,?)",
        (to_email, subject, stored_body if stored_body is not None else body, name, status, error, kind))
    if status == "failed":
        raise RuntimeError(f"delivery failed: {error}")
    return oid
