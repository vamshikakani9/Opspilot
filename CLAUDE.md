# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

OpsPilot is a local full-stack AI app for support teams: Claude triages tickets, answers from company documents via a tool-using agent, and drafts replies that a human must approve. A custom MCP server lets managers ask analytics questions about the database in plain language.

Stack: React (Vite) frontend, FastAPI backend, SQL Server Express database, Claude API + MCP.

## Commands (Windows / PowerShell, run from repo root)

- Python env: `.venv` at the repo root. `.\.venv\Scripts\Activate.ps1`, then `pip install -r backend\requirements.txt`
- Config: copy `.env.example` to `.env` and set `ANTHROPIC_API_KEY` (the model is `CLAUDE_MODEL`, default `claude-sonnet-5-5`)
- Create DB + migrate + seed (idempotent): `.\.venv\Scripts\python db\migrate.py --seed`; `--status` lists applied/pending. Migrations are `db/migrations/NNN_*.sql`, checksummed in `dbo.schema_migrations`: never edit an applied one, add a new numbered file. Schema changes also go there (e.g. a new table the analytics user may read needs its `GRANT SELECT ... TO opspilot_ro` in a migration).
  - For direct `sqlcmd` use the `lpc:` prefix (`-S "lpc:.\SQLEXPRESS" -E -C`). Plain `.\SQLEXPRESS` times out waiting on a named pipe with the installed go-sqlcmd. `migrate.py` uses ODBC and is unaffected.
- Lint: `.\.venv\Scripts\python -m ruff check backend mcp_server db evaluations` (config in `ruff.toml`). Coverage: `cd evaluations; ..\.venv\Scripts\python -m pytest --cov=../backend --cov=../mcp_server --cov=../db`. Frontend tests: `cd frontend; npm test` (vitest + Testing Library). CI is `.github/workflows/ci.yml`. Pinned versions are in `backend/requirements.lock.txt` (regenerate after changing `requirements.txt`).
- Live-eval first run: follow `evaluations/LIVE_RUN.md`; `evaluations/estimate_live_cost.py` estimates the cost first.
- Backend: `cd backend; ..\.venv\Scripts\python -m uvicorn app.main:app --reload --port 8000`
- Frontend: `cd frontend; npm install; npm run dev` (port 5173, proxies `/api` to 8000); `npm run build` for a production build
- Tests live in `evaluations/` (`tests/unit`, `tests/integration`, `tests/evaluation`). Run `cd evaluations; ..\.venv\Scripts\python -m pytest` (single test: `pytest tests/unit/test_hooks.py::test_draft_is_trimmed`). Integration tests use the real database and a scripted fake Claude client, and clean up after themselves. Live evals call real Claude and cost money, so they are skipped unless `RUN_LIVE_EVALS=1` and a real key is set: `pytest tests/evaluation -m live -s`. Dataset: `tests/evaluation/dataset.json`.
- Test files contain SQL like `DROP TABLE` as inputs, and the Claude Code Bash hook blocks any command containing that. Create such files with the Write tool, not a shell heredoc.
- Run the MCP server standalone: `.\.venv\Scripts\python mcp_server\server.py` (stdio)

## Architecture

- `backend/app/agent.py`: two flows. `triage()` forces a `record_triage` tool call for structured output. `draft()` is a manual agent loop with the tools `search_docs` and `draft_reply`.
- **Human-approval invariant:** the agent has no send tool. `draft_reply` only inserts a `replies` row with `status='pending'`. Only the `/api/replies/{id}/approve` endpoint in `main.py` moves a reply to `sent` and resolves the ticket. Keep it that way: never give the agent a tool that sends or approves.
- `backend/app/analytics.py`: spawns `mcp_server/server.py` as a stdio subprocess per question, forwards its tools to Claude, and runs the tool loop. The backend is the MCP *client*.
- `mcp_server/server.py`: read-only analytics tools (`get_schema`, `run_select`, `ticket_summary`). `run_select` first checks for a single SELECT (regex + forbidden keywords), then every query runs under the database user `opspilot_ro` via `EXECUTE AS USER` (created by `db/readonly_schema.sql`: SELECT on `tickets`/`replies`/`documents` only), so SQL Server itself enforces read-only and hides `audit_log`/`api_usage`/`outbox`. It fails closed if that user is missing, has a 15 s query timeout, caps results at 200 rows, and must `REVERT` before the connection returns to the ODBC pool (otherwise the pool is poisoned with "session is in the kill state"). Do not loosen any of it.
- **Claude errors:** `backend/app/ai_errors.py` maps SDK exceptions to `AIError(detail, status)` (429 rate limit, 503 auth/overload, 504 timeout, 502 connection) and `check_response()` turns `refusal` and `max_tokens` stop reasons into errors. `main.py` has handlers so these, missing-credential `TypeError`s and `pyodbc.Error` (503) always return JSON, never a bare 500. `analytics.ask` unwraps `ExceptionGroup`s from the MCP task group so those handlers see the real error. `GET /api/health` reports database/key state (the UI banner uses it).
- **Model request rules (Sonnet 5.5 / Opus 5.5):** never force `tool_choice` (`any`/`tool` is a 400): use `strict: true` tools and name the tool in the prompt, as triage prompt v2 does. `max_tokens` must leave room for adaptive thinking (triage 2000 with `effort: low`, draft/analytics 4000). Clients use `CLAUDE_TIMEOUT_S` (60) and `CLAUDE_MAX_RETRIES` (2); the SDK handles retry/backoff, so do not add retry loops. Refusal fallbacks (`fallbacks` + beta) are not enabled: not yet verified against the SDK docs.
- **API key:** `config.py` treats empty/template values (`sk-ant-...`) as unset and removes them from `os.environ`, so the SDK falls back to a signed-in `ant auth login` profile instead of sending the placeholder.
- **Prompts are versioned** in `backend/prompts/<name>/<version>.md` and loaded by `backend/app/prompts.py` (`render(name, **vars)` returns text and version). Never edit a released version: add `v2.md` and switch `manifest.json` (or set `PROMPT_VERSION_<NAME>`). Never inline prompt text in Python. Triage and draft audit rows record the version used. Tool descriptions and schemas still live in `agent.py`.
- **Agent tool hooks** live in `backend/hooks/` (`pre_tool/`, `post_tool/`, registered in `hooks/__init__.py`). Every agent tool call in `agent.py` and `analytics.py` goes through `run_pre`/`run_post`. Pre hooks can modify input or raise `HookBlocked`, and the reason is returned to Claude as an error result. `block_send_tools` enforces the human-approval invariant. Add new tool guards there, not inline.
- **Claude Code hooks** (for the assistant editing this repo, not the app) live in `.claude/hooks/` and are wired in `.claude/settings.json`. They block edits to `.env` and to released prompt versions, block destructive shell commands, and syntax-check edited `.py` files.
- **Usage tracking** lives in `backend/usage_tracking/`. Every Claude call must go through `tracked_create` / `atracked_create`, never `client.messages.create` directly. (`tracked_stream` / `atracked_stream` for streaming; a unit test fails if any other direct call appears.) They record tokens, cost, latency and errors in the `api_usage` table (`db/usage_schema.sql`, applied separately from `schema.sql`) and never raise on logging failure. Prices are in `cost_calculator.PRICING`; update it when models or prices change. Dashboard: `GET /api/usage/summary`, the Usage tab in the UI, or `python -m usage_tracking.usage_dashboard` from `backend/`.
- **Project skills** are in `.claude/skills/<name>/SKILL.md`: `setup-database`, `run-opspilot`, `new-prompt-version`, `add-agent-tool-hook`, `usage-report`. Use them for those workflows rather than improvising.
- `backend/app/db.py`: thin `pyodbc` helpers (`query`, `execute` returning `SCOPE_IDENTITY`, `audit`). All state-changing actions write to `audit_log`.
- DB connection is Windows auth to `.\SQLEXPRESS`, database `opspilot` (override with `DB_CONN`). Tables: `tickets`, `replies`, `documents`, `audit_log`.
- Doc search is `backend/app/search.py`: LIKE to fetch candidates, then ranked in Python (title hits 3x, plural stemming). SQL Server Express here has no Full-Text Search installed (`FULLTEXTSERVICEPROPERTY('IsFullTextInstalled')` = 0). Swap the module for embeddings later; `agent.search_docs` just calls it.
- **Sending:** `backend/app/outbox.py` `deliver()` is the only way a reply leaves the system, called from `_decide` in `main.py` before the reply is marked `sent`. Transport comes from `OUTBOUND_TRANSPORT` (default `mock`, which only records a row in the `outbox` table). If delivery fails the reply stays `pending` and the API returns 502. Add real transports to `outbox.TRANSPORTS`.
- Approve/reject require a non-empty `reviewer` name (the UI stores it in localStorage); it is the `actor` in the audit log. There are no real logins.
- Frontend: `src/pages/*` (Tickets, Documents, Outbox, Audit, Analytics, Usage), `src/hooks.js` (`useLoad` with polling, `useStoredState`), `src/api.js` (all calls; turns FastAPI validation errors into readable messages).

## Gotchas

- `mcp` must stay pinned `<2`. v2 renamed `FastMCP` and the code uses the v1 API (`mcp.server.fastmcp`).
- The SQL dialect is T-SQL: use `TOP`, not `LIMIT`. This applies to anything Claude is told to write for analytics.
