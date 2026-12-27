"""BR-24 step 1: the intent fields travel from the AI's answer to the ticket row, with safe defaults; real test database, fake Claude."""
import pytest

from app import agent, db
from helpers import FakeClient, message, tool_use
from llm import client as llm_client

EMAIL = "zz_intent@example.com"


def _answer(**over):
    """Builds a full record_triage input including the intent fields."""
    return {"category": "other", "priority": "low", "sentiment": "neutral", "summary": "Asks about opening hours.",
            "similar_ticket_id": None, "assignee": None, "reason": "Fits.", "intent": "informational", "intent_confidence": 0.93,
            "is_english": True, "injection_suspected": False, **over}


def _row(tid):
    """Reads the intent columns of a ticket."""
    return db.query("SELECT status, intent, intent_confidence, is_english, injection_suspected FROM tickets WHERE id=?", (tid,))[0]


def _run(monkeypatch, make_ticket, answer):
    """Triages a new ticket with this scripted answer and returns the ticket id."""
    tid = make_ticket("Hours", "What are your hours?", EMAIL)
    monkeypatch.setattr(llm_client, "client", FakeClient(message(tool_use("record_triage", answer))))
    agent.triage(tid)
    return tid


def test_the_intent_fields_are_stored(monkeypatch, make_ticket):
    """Intent, confidence, language and injection flag land on the ticket next to the classification."""
    row = _row(_run(monkeypatch, make_ticket, _answer()))
    assert (row["status"], row["intent"], row["is_english"], row["injection_suspected"]) == ("triaged", "informational", True, False)
    assert row["intent_confidence"] == pytest.approx(0.93)


def test_a_needs_action_non_english_and_injection_answer_is_stored_as_given(monkeypatch, make_ticket):
    """The other values are kept too."""
    row = _row(_run(monkeypatch, make_ticket, _answer(intent="needs_action", intent_confidence=0.6, is_english=False, injection_suspected=True)))
    assert (row["intent"], row["is_english"], row["injection_suspected"]) == ("needs_action", False, True)


@pytest.mark.parametrize("drop", [["intent"], ["intent_confidence"], ["intent", "intent_confidence", "is_english", "injection_suspected"]])
def test_an_answer_without_intent_still_triages_and_defaults_to_needs_action(monkeypatch, make_ticket, drop):
    """An old-style or incomplete answer is not an InvalidClassification (so no retry, no failed batch): it just never auto-replies."""
    answer = {k: v for k, v in _answer().items() if k not in drop}
    row = _row(_run(monkeypatch, make_ticket, answer))
    assert row["status"] == "triaged" and row["intent"] == "needs_action" and row["intent_confidence"] == 0
    assert row["is_english"] is False and row["injection_suspected"] is True


def test_a_garbled_intent_defaults_safely_and_the_classification_still_applies(monkeypatch, make_ticket):
    """A wrong intent value does not stop category, priority and sentiment being stored."""
    tid = _run(monkeypatch, make_ticket, _answer(intent="maybe", intent_confidence=7))
    row = db.query("SELECT category, priority, intent FROM tickets WHERE id=?", (tid,))[0]
    assert (row["category"], row["priority"], row["intent"]) == ("other", "low", "needs_action")


def test_batch_results_go_through_the_same_safe_path(make_ticket):
    """apply_triage (used by batch results) stores intent and does not raise for an answer with no intent fields."""
    tid = make_ticket("Hours", "What are your hours?", EMAIL)
    old_style = {k: v for k, v in _answer().items() if k not in ("intent", "intent_confidence", "is_english", "injection_suspected")}
    agent.apply_triage(tid, [tool_use("record_triage", old_style)], "v7")
    assert _row(tid)["intent"] == "needs_action"


def test_the_request_carries_the_static_tool_and_the_v9_prompts(make_ticket):
    """The tool in the request is the module's static schema (cache-safe) and the active prompts are the new versions."""
    tid = make_ticket("Hours", "What are your hours?", EMAIL)
    request, pv = agent.triage_request(tid)
    assert request["tools"] == [agent.TRIAGE_TOOL] and pv == "v9" and "tool_choice" not in request
    assert "informational" in request["system"][0]["text"] and request["system"][0]["cache_control"] == {"type": "ephemeral"}
