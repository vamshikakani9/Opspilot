"""Rules behind the "is a triage eval due" decision. No database."""
from usage_tracking.eval_results import status_from

LATEST = {"ran_at": "2026-12-01 10:00:00", "model": "claude-sonnet-5-5", "prompt_version": "v4", "cases": 16,
          "category_accuracy": 0.9, "priority_accuracy": 0.8}


def test_an_eval_is_due_when_it_has_never_been_run():
    """No stored result means the first run is due."""
    s = status_from(None, "claude-sonnet-5-5", "v4")
    assert s["due"] and "never been run" in s["reason"] and s["latest"] is None


def test_an_eval_is_due_when_the_triage_prompt_changed():
    """A new prompt version invalidates the earlier accuracy figure."""
    s = status_from(LATEST, "claude-sonnet-5-5", "v5")
    assert s["due"] and "v4 to v5" in s["reason"] and s["current"] == {"model": "claude-sonnet-5-5", "prompt_version": "v5"}


def test_an_eval_is_due_when_the_model_changed():
    """The same prompt on another model can score differently."""
    s = status_from(LATEST, "claude-opus-5-5", "v4")
    assert s["due"] and "claude-sonnet-5-5 to claude-opus-5-5" in s["reason"]


def test_an_eval_is_not_due_when_prompt_and_model_match_the_last_run():
    """The latest result is still valid."""
    s = status_from(LATEST, "claude-sonnet-5-5", "v4")
    assert not s["due"] and s["latest"] is LATEST and "matches" in s["reason"]
