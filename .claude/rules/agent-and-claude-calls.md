---
paths:
  - "backend/app/agent.py"
  - "backend/app/analytics.py"
  - "backend/llm/**"
  - "backend/hooks/**"
  - "backend/usage_tracking/**"
---

# Agent, hooks and Claude calls

**Human-approval invariant.** The agent has no tool that sends or approves. `draft_reply` only inserts a `replies` row with `status='pending'`. Only `/api/replies/{id}/approve` in `main.py` marks a reply `sent`, through `outbox.deliver()`. Never add a tool that sends, approves, publishes or resolves, and keep `block_send_tools` in place.

**Every Claude call goes through `backend/llm/client.py`.** Use `claude.create(task, ...)` / `claude.acreate(...)`: it applies the task's settings from `llm/models.py`, records usage via `usage_tracking` (`tracked_create` / `atracked_create`; `tracked_stream` / `atracked_stream` if streaming is ever added) and checks the stop reason. Never call `client.messages.create` directly and never build an SDK client or set `model` / `max_tokens` / `effort` in `agent.py` or `analytics.py`; unit tests fail otherwise. Logging must never raise into the caller.

**Every agent tool call goes through hooks.** Use `run_pre` / `run_post`; add guards in `backend/hooks/` (see the `add-agent-tool-hook` skill), not inline in `agent.py` or `analytics.py`.

**Model request rules (Sonnet 5.5 / Opus 5.5):**
- Change a task's model, `max_tokens` or effort only in `llm/models.py`.
- Never force `tool_choice` (`any` / `tool` is a 400). Use `strict: true` tools and name the tool in the prompt.
- `max_tokens` must leave room for adaptive thinking (triage 2000 with `effort: low`, draft and analytics 4000).
- Do not add retry loops: the SDK retries (`CLAUDE_MAX_RETRIES`, `CLAUDE_TIMEOUT_S`).
- Check `stop_reason` with `check_response()`: `refusal` and `max_tokens` are errors, not answers.

**Errors.** Map SDK exceptions with `llm.errors.translate()`; endpoints must return JSON errors (429/502/503/504), never a bare 500. In `analytics.ask`, unwrap `ExceptionGroup`s from the MCP task group so those handlers see the real error.

**Prices.** When a model or price changes, update `cost_calculator.PRICING` and its tests; a model missing from it logs $0.

**Not verified yet.** None of this has run against the real API (see `evaluations/LIVE_RUN.md`). Do not state that a Claude-facing change "works" on the strength of the fake-client tests alone.
