"""outbox.deliver with the database stubbed out."""
import pytest

from app import db, outbox

REPLY = {"id": 7, "draft": "Hello, your refund is on its way."}
TICKET = {"id": 3, "customer_email": "ann@example.com", "subject": "Refund"}


@pytest.fixture
def rows(monkeypatch):
    captured = []
    monkeypatch.setattr(db, "execute", lambda sql, params=(): captured.append(params) or 99)
    return captured


def test_success_records_a_delivered_row(rows, monkeypatch):
    sent = []
    monkeypatch.setitem(outbox.TRANSPORTS, "mock", lambda *a: sent.append(a))
    assert outbox.deliver(REPLY, TICKET) == 99
    assert sent == [("ann@example.com", "Re: Refund", "Hello, your refund is on its way.")]
    reply_id, ticket_id, to, subject, body, transport, status, error = rows[0]
    assert (reply_id, ticket_id, to, subject, transport, status, error) == (
        7, 3, "ann@example.com", "Re: Refund", "mock", "delivered", None)


def test_failure_is_recorded_then_raised(rows, monkeypatch):
    def boom(*a):
        raise ConnectionError("smtp down")
    monkeypatch.setitem(outbox.TRANSPORTS, "mock", boom)
    with pytest.raises(RuntimeError, match="smtp down"):
        outbox.deliver(REPLY, TICKET)
    assert rows[0][6] == "failed" and "smtp down" in rows[0][7]


def test_unknown_transport_raises_before_touching_the_database(rows, monkeypatch):
    monkeypatch.setenv("OUTBOUND_TRANSPORT", "carrier-pigeon")
    with pytest.raises(RuntimeError, match="unknown OUTBOUND_TRANSPORT"):
        outbox.deliver(REPLY, TICKET)
    assert rows == []


def test_long_errors_are_truncated_for_the_column(rows, monkeypatch):
    def boom(*a):
        raise ValueError("x" * 2000)
    monkeypatch.setitem(outbox.TRANSPORTS, "mock", boom)
    with pytest.raises(RuntimeError):
        outbox.deliver(REPLY, TICKET)
    assert len(rows[0][7]) <= 500
