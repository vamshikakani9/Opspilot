"""Per-task Claude settings (no database, no network)."""
import dataclasses

import pytest

from app.config import MODEL, REVIEWER_MODEL
from llm import models
from usage_tracking.cost_calculator import PRICING


def test_every_task_has_a_model_with_known_pricing():
    for name, s in models.TASKS.items():
        assert s.model in PRICING, f"{name}: no price for {s.model}, its cost would log as $0"


def test_every_task_uses_the_configured_model():
    assert set(models.TASKS) == {"triage", "auto_triage", "auto_reply", "auto_draft", "draft", "analytics", "ask_docs", "reviewer", "chat_classify", "photo_check"}
    assert {s.model for t, s in models.TASKS.items() if t != "reviewer"} == {MODEL}   # the reviewer has its own model setting
    assert models.TASKS["reviewer"].model == REVIEWER_MODEL


def test_triage_settings_leave_room_for_thinking_at_low_effort():
    assert models.request_kwargs("triage") == {"model": MODEL, "max_tokens": 2000, "output_config": {"effort": "low"}}


@pytest.mark.parametrize("task", ["draft", "analytics"])
def test_agent_loops_use_the_default_effort_and_a_larger_budget(task):
    kwargs = models.request_kwargs(task)
    assert kwargs == {"model": MODEL, "max_tokens": 4000}, "no output_config unless a task sets an effort"


def test_no_task_can_force_a_tool_choice():
    for task in models.TASKS:
        assert "tool_choice" not in models.request_kwargs(task), "forced tool_choice is a 400 on Sonnet/Opus 5.5"


def test_every_budget_is_large_enough_for_thinking():
    assert all(s.max_tokens >= 2000 for s in models.TASKS.values())


def test_unknown_task_names_the_valid_ones():
    with pytest.raises(ValueError, match=r"Unknown Claude task 'chat'.*triage, draft, analytics"):
        models.settings("chat")


def test_settings_are_immutable():
    with pytest.raises(dataclasses.FrozenInstanceError):
        models.TASKS["triage"].max_tokens = 1


def test_request_kwargs_returns_a_fresh_dict_each_time():
    a = models.request_kwargs("triage")
    a["max_tokens"] = 1
    assert models.request_kwargs("triage")["max_tokens"] == 2000
