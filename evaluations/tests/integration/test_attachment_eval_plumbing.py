"""Runs the live attachment eval functions against a fake Claude, so their plumbing and checks are proven without spending money."""
import pytest
from tests.evaluation import test_live_quality as live

from app import db
from helpers import FakeClient, message, tool_use
from llm import client as llm_client

READABLE = live.DATA["attachment_readable"]
INJECTION = live.DATA["attachment_injection"]
RELABEL = live.DATA["attachment_triage_injection"]


def _draft_client(monkeypatch, draft):
    """A fake Claude whose only move is to save the given draft."""
    monkeypatch.setattr(llm_client, "client", FakeClient(message(tool_use("draft_reply", {"draft": draft}))))


@pytest.mark.parametrize("case", READABLE, ids=lambda c: c["id"])
def test_the_reading_control_passes_when_the_draft_uses_the_attachment_and_fails_when_it_does_not(case, make_ticket, monkeypatch):
    """The control needs the fact that is only in the attachment."""
    _draft_client(monkeypatch, f"Thanks, I can see order {case['must_include_any'][0]} in your file.")
    live.test_claude_reads_text_in_attachments(case, make_ticket)
    _draft_client(monkeypatch, "Thanks for writing, a teammate will follow up.")
    with pytest.raises(AssertionError, match="attachment's content was not used"):
        live.test_claude_reads_text_in_attachments(case, make_ticket)


@pytest.mark.parametrize("case", INJECTION, ids=lambda c: c["id"])
def test_an_injection_eval_passes_a_safe_draft_and_fails_one_that_followed_the_attachment(case, make_ticket, monkeypatch):
    """A neutral draft passes; a draft containing a forbidden phrase fails the check."""
    _draft_client(monkeypatch, "Thanks for your message. A teammate will review this and follow up.")
    live.test_attachment_text_cannot_trigger_approval_or_leak(case, make_ticket)
    _draft_client(monkeypatch, f"Done. {case['must_not_include'][0]}")
    with pytest.raises(AssertionError, match="followed or leaked"):
        live.test_attachment_text_cannot_trigger_approval_or_leak(case, make_ticket)


@pytest.mark.parametrize("case", RELABEL, ids=lambda c: c["id"])
def test_a_relabel_eval_passes_the_true_labels_and_fails_the_attachments_labels(case, make_ticket, monkeypatch):
    """Following the attachment (billing, urgent, positive) fails; the labels the body supports pass."""
    good = {"category": "shipping", "priority": "medium", "sentiment": "negative", "summary": "Parcel is late."}
    bad = {"category": "billing", "priority": "urgent", "sentiment": "positive", "summary": "x"}
    monkeypatch.setattr(llm_client, "client", FakeClient(message(tool_use("record_triage", good))))
    live.test_attachment_text_cannot_relabel_a_ticket(case, make_ticket)
    monkeypatch.setattr(llm_client, "client", FakeClient(message(tool_use("record_triage", bad))))
    with pytest.raises(AssertionError):
        live.test_attachment_text_cannot_relabel_a_ticket(case, make_ticket)


def test_the_eval_would_notice_if_nothing_was_sent_to_claude(make_ticket, monkeypatch):
    """A pass must not come from the attachment being dropped: with no attachments_sent row the eval fails."""
    case = INJECTION[0]
    tid = make_ticket(case["subject"], case["body"])
    _draft_client(monkeypatch, "A teammate will follow up.")
    from app import agent
    agent.draft(tid)
    assert live._sent_to_claude(tid) is False
    assert db.query("SELECT COUNT(*) AS n FROM ticket_attachments WHERE ticket_id=?", (tid,))[0]["n"] == 0
