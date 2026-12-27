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

- **Approval invariant:** the agent has no tool that sends, approves, publishes or resolves. `draft_reply` only inserts a `replies` row with `status='pending'`; only `/api/replies/{id}/approve` in `main.py` marks `sent`, through `outbox.deliver()`. **One exception (BR-24):** `auto_send.send_due()` (a fixed, non-AI job, never a tool) sends an AI auto-reply held for the lead-enabled auto-reply path after the hold; `auto_reply.py` (the module that calls the AI) must never reference the outbox, and a test pins that only `main.py` and `auto_send.py` call `outbox.deliver(`. Keep `block_send_tools` in place.
- **Claude calls:** all go through `llm/client.py` (`claude.create` / `acreate` / `stream`, `submit_batch` / `batch_status` / `batch_results`). It applies the task's settings from `llm/models.py` (`TASKS`: triage, draft, analytics, ask_docs), records usage and checks the stop reason; a streaming caller runs `check_response` on the final message.
  - Never call `client.messages.create`, build an SDK client, or set `model` / `max_tokens` / `effort` in `agent.py` or `analytics.py` (unit tests fail). Change task settings only in `llm/models.py`.
  - Usage tracking (`tracked_create`, `atracked_create`, `tracked_stream`, `atracked_stream`; table `api_usage`) must never raise into the caller.
  - Tests replace `llm.client.client` / `aclient` with scripted fakes.
- **Tool calls** go through `run_pre` / `run_post`. Add guards in `backend/hooks/` (skill `add-agent-tool-hook`), not inline. A pre hook may modify input or raise `HookBlocked` (the reason goes to Claude as an error result).
- **Request rules (Sonnet 5.5 / Opus 5.5):**
  - Never force `tool_choice` (`any` / `tool` is a 400): use `strict: true` tools and name the tool in the prompt.
  - `max_tokens` leaves room for adaptive thinking (triage and auto_triage 2000 with `effort: low`; draft and analytics 4000).
  - No retry loops: the SDK retries (`CLAUDE_MAX_RETRIES` 2, `CLAUDE_TIMEOUT_S` 60).
  - `check_response()` turns `refusal` and `max_tokens` into errors. Refusal fallbacks are not enabled (unverified).
- **Errors:** `llm.errors.translate()` maps SDK exceptions to `AIError` (429, 503 auth/overload, 504 timeout, 502 connection). Endpoints return JSON, never a bare 500 (also for a missing-credential `TypeError` and `pyodbc.Error`, 503). `analytics.ask` unwraps `ExceptionGroup`s from the MCP task group.
- **Key:** `config.py` treats empty or template (`sk-ant-...`) values as unset and removes them from `os.environ`, so the SDK falls back to the `ant auth login` profile.
- **Prices:** on a model or price change update `cost_calculator.PRICING` and its tests (a missing model is counted at the highest known price and flagged `pricing_known=False`).
- **Prompt cache (triage):** `tools` then `system` must stay byte-identical across tickets (tested); the cache breakpoint is on the system block. Check `cached_tokens > 0` on the second automatic analysis in the live run.
- **Unverified:** none of this has run against the real API (`evaluations/LIVE_RUN.md`); never say a Claude-facing change "works" from fake-client tests alone.
