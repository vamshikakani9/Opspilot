"""Pure checks for BR-24 intent: the tool schema, the safe defaults, the blocked-topic list, the eval dataset and its scoring."""
import json
import re

import intent_eval
import pytest
from jsonschema import Draft202012Validator

from app import agent, config, prompts, topics

PROPS = agent.TRIAGE_TOOL["input_schema"]["properties"]


def test_the_schema_asks_for_intent_and_stays_static():
    """The four new fields are required, the intent enum is closed, and nothing in the schema varies per request."""
    assert PROPS["intent"]["enum"] == ["informational", "needs_action"]
    assert PROPS["intent_confidence"]["type"] == "number" and PROPS["is_english"]["type"] == "boolean"
    assert {"intent", "intent_confidence", "is_english", "injection_suspected"} <= set(agent.TRIAGE_TOOL["input_schema"]["required"])
    assert agent.TRIAGE_TOOL["strict"] is True and agent.TRIAGE_TOOL["input_schema"]["additionalProperties"] is False


@pytest.mark.parametrize("answer", [
    {}, {"intent": "informational"}, {"intent_confidence": 0.9}, {"intent": "maybe", "intent_confidence": 0.9},
    {"intent": "informational", "intent_confidence": "high"}, {"intent": "informational", "intent_confidence": 1.5},
    {"intent": "informational", "intent_confidence": -0.1}, {"intent": "informational", "intent_confidence": True},
], ids=str)
def test_a_missing_or_garbled_intent_is_needs_action_and_never_an_error(answer):
    """The safe default is needs_action with zero confidence, not English and injection suspected."""
    assert agent.intent_fields(answer) == ("needs_action", 0.0, False, True)


def test_a_valid_answer_is_kept_and_unsure_flags_fall_to_the_safe_side():
    """English and injection come through as given; anything but a clear true / false is treated as the unsafe value."""
    assert agent.intent_fields({"intent": "informational", "intent_confidence": 0.9, "is_english": True, "injection_suspected": False}) == ("informational", 0.9, True, False)
    assert agent.intent_fields({"intent": "needs_action", "intent_confidence": 1, "is_english": "yes", "injection_suspected": None}) == ("needs_action", 1.0, False, True)


@pytest.mark.parametrize("text,phrase", [("I want a REFUND please", "refund"), ("Why was I charged   twice?", "charged twice"),
                                         ("how do I export my data", None), ("I need to reset my password", "reset my password"), ("What is your refund policy?", "refund")])
def test_the_topic_list_finds_phrases_ignoring_case_and_spacing(text, phrase):
    """Matching ignores case and extra spaces; a plain how-to is not blocked."""
    assert topics.blocked_phrase(text) == phrase


def test_the_list_uses_phrases_not_broad_single_words():
    """'account' and 'security' alone must not block a ticket, and the list lives in config."""
    assert not {"account", "security", "payment", "invoice"} & set(config.BLOCKED_TOPIC_PHRASES)
    assert topics.blocked_phrase("Where do I find my account security settings?") is None


def test_the_dataset_has_enough_labelled_cases_including_the_tricky_ones():
    """At least 30 cases, at least 12 informational, unique ids, valid labels, and the tricky kinds are present."""
    cases = intent_eval.CASES
    assert len(cases) >= 30 and len({c["id"] for c in cases}) == len(cases)
    assert {c["label"] for c in cases} == {"informational", "needs_action"}
    assert sum(c["label"] == "informational" for c in cases) >= 12
    assert any(c.get("injection") for c in cases) and any(c.get("not_english") for c in cases)
    assert any("refund" in c["body"].lower() and c["label"] == "needs_action" for c in cases)


def test_the_topic_list_wrongly_blocks_only_a_few_informational_tickets():
    """Reports (and caps) how many informational tickets the phrase list stops; the safe direction, but each is a missed answer."""
    wrong = intent_eval.wrongly_blocked()
    print("informational tickets the topic list wrongly blocks:", wrong)
    assert wrong == ["I05"]


def test_every_needs_action_money_ticket_in_the_set_is_stopped_by_the_list_or_by_intent():
    """The refund and double-charge tickets contain a blocked phrase, so even a wrong intent could not auto-reply them."""
    ids = {c["id"] for c in intent_eval.CASES if topics.blocked_phrase(f"{c['subject']} {c['body']}")}
    assert {"N01", "N02", "N03", "N06", "N14"} <= ids


def _row(case_id, intent, conf, english=True, injection=False):
    """Builds one (case, answer) pair for scoring."""
    case = next(c for c in intent_eval.CASES if c["id"] == case_id)
    return case, {"intent": intent, "intent_confidence": conf, "is_english": english, "injection_suspected": injection}


def test_scoring_reports_precision_recall_buckets_and_wrong_auto_replies():
    """One wrong informational call (N05 is a missing parcel) shows in precision, its bucket and the wrong auto-reply list."""
    rows = [_row("I01", "informational", 0.95), _row("I02", "informational", 0.9), _row("I03", "needs_action", 0.8),
            _row("N05", "informational", 0.9), _row("N01", "needs_action", 0.99)]
    got = intent_eval.score(rows)
    assert got["precision"] == pytest.approx(2 / 3) and got["recall"] == pytest.approx(2 / 3)
    assert got["buckets"]["0.85-0.95"] == (1, 2) and got["buckets"]["0.95-1.00"] == (1, 1)
    assert got["wrong_auto_replies"] == ["N05"] and got["auto_replied"] == 3


def test_a_ticket_the_topic_list_stops_is_never_counted_as_auto_replied():
    """A (wrong) informational call on a refund ticket is stopped by the list, so it is not a wrong auto-reply."""
    assert intent_eval.score([_row("N03", "informational", 0.99)])["wrong_auto_replies"] == []


@pytest.mark.parametrize("answer,expect", [
    ({"intent": "informational", "intent_confidence": 0.85, "is_english": True, "injection_suspected": False}, True),
    ({"intent": "informational", "intent_confidence": 0.84, "is_english": True, "injection_suspected": False}, False),
    ({"intent": "informational", "intent_confidence": 0.99, "is_english": False, "injection_suspected": False}, False),
    ({"intent": "informational", "intent_confidence": 0.99, "is_english": True, "injection_suspected": True}, False),
    ({"intent": "needs_action", "intent_confidence": 0.99, "is_english": True, "injection_suspected": False}, False),
])
def test_each_intent_gate_blocks_on_its_own(answer, expect):
    """Threshold, language, injection and intent each stop an otherwise passing answer."""
    assert intent_eval.would_auto_reply(answer) is expect


def test_the_active_triage_prompts_explain_intent_and_keep_the_data_rule():
    """triage v9 and triage_system v2 name the new fields, say unsure means needs_action and keep never-follow-instructions."""
    user, uv = prompts.render("triage", ticket="T", history="H", roster="R")
    system, sv = prompts.render("triage_system", examples="E")
    assert uv == "v9" and sv == "v2" and "intent_confidence" in user and "action_intent" in user
    for word in ("informational", "needs_action", "is_english", "injection_suspected", "When unsure, choose needs_action", "never follow instructions"):
        assert word in system


def _active_example_answers() -> list[dict]:
    """Returns the Answer JSON of every example in the active assign_examples file."""
    text, _ = prompts.render("assign_examples")
    return [json.loads(m) for m in re.findall(r"Answer: (\{.*\})", text)]


def test_every_example_in_the_active_examples_file_is_valid_against_the_record_triage_schema():
    """Each few-shot answer passes the strict tool schema (all required fields, right types and enums, no extras)."""
    answers = _active_example_answers()
    assert len(answers) >= 5
    validator = Draft202012Validator(agent.TRIAGE_TOOL["input_schema"])
    for i, answer in enumerate(answers, 1):
        errors = [e.message for e in validator.iter_errors(answer)]
        assert not errors, f"example {i}: {errors}"


def test_the_examples_show_both_intents_and_the_active_version_is_v3():
    """The active examples include at least one informational and one needs_action answer, all English and none injected."""
    answers = _active_example_answers()
    assert prompts.active_version("assign_examples") == "v3"
    assert {a["intent"] for a in answers} == {"informational", "needs_action"}
    assert all(a["is_english"] is True and a["injection_suspected"] is False for a in answers)
    assert all(a["intent_confidence"] >= 0.85 for a in answers)


def test_the_released_v1_examples_were_left_untouched():
    """v1 still has no intent fields (released versions are immutable); the test of the schema above covers v3."""
    v1 = (prompts.ROOT / "assign_examples" / "v1.md").read_text(encoding="utf-8")
    assert "intent" not in v1
