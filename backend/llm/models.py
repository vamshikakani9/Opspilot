"""Per-task Claude request settings: which model, how many output tokens, how much effort.

One place to change them. Rules this table encodes (Sonnet 5.5 / Opus 5.5):
- max_tokens must leave room for adaptive thinking, which counts against it; too small and the answer is
  cut off (check_response turns that into an error).
- Effort is the thinking-depth control. Triage is a simple classification, so it runs at "low"; the agent loops
  use the model default.
- Never force tool_choice (any/tool is a 400 on these models). Tool use is steered by `strict: true` tools
  and a prompt that names the tool, so there is no tool_choice setting here on purpose.

The model comes from CLAUDE_MODEL (config.MODEL). Prices for it must exist in usage_tracking.cost_calculator.PRICING.
"""
from dataclasses import dataclass

from app.config import MODEL, REVIEWER_MODEL


@dataclass(frozen=True)
class TaskSettings:
    model: str
    max_tokens: int
    effort: str | None = None  # output_config.effort; None = the model's default


TASKS: dict[str, TaskSettings] = {
    "triage": TaskSettings(MODEL, max_tokens=2000, effort="low"),
    # Same settings as triage; a separate name so api_usage can tell automatic analysis (capped per day) from a person's click.
    "auto_triage": TaskSettings(MODEL, max_tokens=2000, effort="low"),
    "draft": TaskSettings(MODEL, max_tokens=4000),
    "analytics": TaskSettings(MODEL, max_tokens=4000),
    "auto_reply": TaskSettings(MODEL, max_tokens=2000, effort="low"),  # BR-24: a short grounded reply that may be sent unreviewed
    "ask_docs": TaskSettings(MODEL, max_tokens=3000, effort="low"),  # a short grounded answer: low effort keeps the first words fast
    "auto_draft": TaskSettings(MODEL, max_tokens=4000),  # BR-24 2b: same as draft; its own name so the daily automatic cap counts it
    # Live chat on Lumo: reads one chat message into intent, category, sentiment and the other fields the auto-reply checks use (same settings as triage).
    # Photo damage check: one vision call that returns a strict assessment (about 150 tokens); the rest is room for thinking.
    "photo_check": TaskSettings(MODEL, max_tokens=2000, effort="low"),
    "chat_classify": TaskSettings(MODEL, max_tokens=2000, effort="low"),
    # The reviewer agent: a short JSON verdict (about 100 tokens); the rest of the budget is room for thinking. Its model is REVIEWER_MODEL.
    "reviewer": TaskSettings(REVIEWER_MODEL, max_tokens=2000, effort="low"),
}


def settings(task: str) -> TaskSettings:
    try:
        return TASKS[task]
    except KeyError:
        raise ValueError(f"Unknown Claude task {task!r}; known tasks: {', '.join(TASKS)}") from None


def request_kwargs(task: str) -> dict:
    """The model/max_tokens/effort part of a Messages request for this task."""
    s = settings(task)
    kwargs: dict = {"model": s.model, "max_tokens": s.max_tokens}
    if s.effort:
        kwargs["output_config"] = {"effort": s.effort}
    return kwargs
