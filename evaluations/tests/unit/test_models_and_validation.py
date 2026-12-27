import pytest
from pydantic import ValidationError

from app.main import Decision, DocumentIn, TicketIn
from usage_tracking.cost_calculator import calculate
from usage_tracking.usage_models import CostBreakdown, TokenUsage, UsageRecord


# ------------------------------------------------------------ request models
@pytest.mark.parametrize("email", ["a@b.co", "first.last+tag@sub.example.org"])
def test_valid_emails(email):
    assert TicketIn(customer_email=email, subject="s", body="b").customer_email == email


@pytest.mark.parametrize("email", ["", "plain", "a@b", "a b@c.com", "@x.com", "a@.com "])
def test_invalid_emails(email):
    with pytest.raises(ValidationError):
        TicketIn(customer_email=email, subject="s", body="b")


def test_ticket_length_limits():
    with pytest.raises(ValidationError):
        TicketIn(customer_email="a@b.co", subject="s" * 301, body="b")
    with pytest.raises(ValidationError):
        TicketIn(customer_email="a@b.co", subject="s", body="b" * 10001)


def test_document_and_decision_limits():
    """Documents need a title, and a decision's edited draft is capped at 10,000 characters."""
    with pytest.raises(ValidationError):
        DocumentIn(title="", content="c")
    with pytest.raises(ValidationError):
        Decision(edited_draft="x" * 10001)
    assert Decision().edited_draft is None


# -------------------------------------------------------------- usage models
def test_token_usage_adds_and_totals():
    a, b = TokenUsage(1, 2, 3, 4), TokenUsage(10, 20, 30, 40)
    assert (a + b) == TokenUsage(11, 22, 33, 44) and (a + b).total_tokens == 110


def test_usage_record_to_dict_has_derived_fields():
    t = TokenUsage(input_tokens=1000, output_tokens=500)
    rec = UsageRecord("triage", "claude-sonnet-5-5", t, calculate("claude-sonnet-5-5", t), 120, "ok", request_id="msg_1")
    d = rec.to_dict()
    assert d["total_tokens"] == 1500 and d["cost_usd"] == pytest.approx(0.007) and d["status"] == "ok"


def test_zero_usage_costs_nothing():
    assert calculate("claude-sonnet-5-5", TokenUsage()).total_usd == 0


def test_cost_breakdown_total_is_the_sum_of_parts():
    assert CostBreakdown(1, 2, 3, 4).total_usd == 10
