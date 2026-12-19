---
paths:
  - "backend/app/agent.py"
  - "backend/app/analytics.py"
  - "backend/llm/**"
  - "backend/hooks/**"
  - "backend/usage_tracking/**"
  - "backend/app/config.py"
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

## Details moved from CLAUDE.md

- `backend/app/agent.py` has two flows: `triage()` forces a `record_triage` tool call for structured output; `draft()` is a manual agent loop with tools `search_docs`, `get_customer_history`, `get_ticket`, `draft_reply`.
- `llm/client.py` is the only place that builds SDK clients and calls the Messages API; `llm/models.py` `TASKS`: triage, draft, analytics, ask_docs.
  - `claude.stream(task, **request)` opens a streamed call (usage via `tracked_stream`; the caller runs `check_response` on the final message after the block). `submit_batch` / `batch_status` / `batch_results` serve the Message Batches API.
  - Tests replace `llm.client.client` / `llm.client.aclient` with scripted fakes. No caching module yet: add when needed.
- Clients use `CLAUDE_TIMEOUT_S` (60) and `CLAUDE_MAX_RETRIES` (2). The one-time retry of an invalid triage answer is a different case (see `feature-tickets.md`).
- Refusal fallbacks (`fallbacks` + beta) are not enabled: not yet verified against SDK docs.
- **API key:** `config.py` (`backend/app/config.py`) treats empty/template values (`sk-ant-...`) as unset and removes them from `os.environ`, so the SDK falls back to a signed-in `ant auth login` profile instead of sending the placeholder.
- **Claude errors:** `llm/errors.py` maps SDK exceptions to `AIError(detail, status)` (429 rate limit, 503 auth/overload, 504 timeout, 502 connection); `check_response()` turns `refusal` and `max_tokens` stop reasons into errors.
  - `main.py` handlers make these, missing-credential `TypeError`s and `pyodbc.Error` (503) always return JSON, never a bare 500. `GET /api/health` reports database/key state (UI banner).
- **Agent tool hooks** (`backend/hooks/`: `pre_tool/`, `post_tool/`, registered in `hooks/__init__.py`): pre hooks can modify input or raise `HookBlocked` (reason returned to Claude as an error result). `block_send_tools` enforces the approval invariant.
- **Usage tracking** (`backend/usage_tracking/`): records tokens, cost, latency, errors in `api_usage` (migration `002_usage.sql`); a unit test fails on any other direct `client.messages.create` call. Dashboard: `GET /api/usage/summary`, the Usage tab, or `python -m usage_tracking.usage_dashboard` from `backend/`.
