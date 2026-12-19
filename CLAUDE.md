# CLAUDE.md

Guidance for Claude Code (claude.ai/code) in this repository.

OpsPilot: local full-stack AI app for support teams. Claude triages tickets, answers from company documents via a tool-using agent, and drafts replies a human must approve. A custom MCP server answers managers' plain-language analytics questions. Stack: React (Vite), FastAPI, SQL Server Express, Claude API + MCP.

## Commands (Windows / PowerShell, from repo root)

- Env: `.venv` at root; `.\.venv\Scripts\Activate.ps1`, `pip install -r backend\requirements.txt`. Pinned versions: `backend/requirements.lock.txt` (regenerate after changing `requirements.txt`).
- Config: copy `.env.example` to `.env`, set `ANTHROPIC_API_KEY` (model is `CLAUDE_MODEL`, default `claude-sonnet-5-5`).
- DB create + migrate + seed (idempotent): `.\.venv\Scripts\python db\migrate.py --seed`; `--status` lists applied/pending.
  - Migrations: `db/migrations/NNN_*.sql`, checksummed in `dbo.schema_migrations`. Never edit an applied one; add a new numbered file. All schema changes go there (a table the analytics user may read needs `GRANT SELECT ... TO opspilot_ro` in a migration).
  - Direct `sqlcmd`: use `-S "lpc:.\SQLEXPRESS" -E -C` (plain `.\SQLEXPRESS` times out on a named pipe with go-sqlcmd). `migrate.py` uses ODBC, unaffected.
- Lint: `.\.venv\Scripts\python -m ruff check backend mcp_server db evaluations` (`ruff.toml`). CI: `.github/workflows/ci.yml`.
- Backend: `cd backend; ..\.venv\Scripts\python -m uvicorn app.main:app --reload --port 8000`.
- Frontend: `cd frontend; npm install; npm run dev` (port 5173, proxies `/api` to 8000); `npm run build` for production; `npm test` (vitest + Testing Library).
- MCP server standalone: `.\.venv\Scripts\python mcp_server\server.py` (stdio).
- Tests live in `evaluations/` (`tests/unit`, `tests/integration`, `tests/evaluation`).
  - Run: `cd evaluations; ..\.venv\Scripts\python -m pytest`; single test: `pytest tests/unit/test_hooks.py::test_draft_is_trimmed`; coverage: add `--cov=../backend --cov=../mcp_server --cov=../db`.
  - Integration tests use the real database and a scripted fake Claude client, and clean up after themselves.
  - Live evals call real Claude and cost money: skipped unless `RUN_LIVE_EVALS=1` and a real key; run `pytest tests/evaluation -m live -s`. Dataset: `tests/evaluation/dataset.json`. First run: follow `evaluations/LIVE_RUN.md`; `evaluations/estimate_live_cost.py` estimates cost first.
  - Test files contain SQL like `DROP TABLE` as inputs and the Bash hook blocks commands containing it: create such files with the Write tool, not a shell heredoc.
- **Before deploying or adding a feature:** `cd evaluations; ..\.venv\Scripts\python run_report.py` runs backend + frontend, writes `evaluations/reports/<date>_<time>_<PASS|FAIL|PARTIAL>.md` and a row in `reports/HISTORY.md`; exit 0 only for PASS.
  - Every test file must be listed in `evaluations/features.py` (`FILE_FEATURE`, plus `RULES` for files spanning features) or the run aborts; this also gives `pytest -m <feature>`.
  - Never hand-edit reports.
- **Triage eval runs (BR-16):** `cd evaluations; ..\.venv\Scripts\python run_evals.py --check` (free) says whether the live triage eval is due: never run, or triage prompt version or model differs from the last recorded run (`usage_tracking/eval_results.py`, table `eval_results`, migration 007).
  - `run_evals.py` alone shows due status and estimated cost, then stops. `--yes` runs only `test_triage_accuracy` against real Claude (spends money); `--force` reruns when nothing changed.
  - `test_triage_accuracy` saves its score before asserting the 75% floor. `run_report.py` prints and records the status in every report (informational, never changes PASS/FAIL).

## Architecture: core

- `backend/app/agent.py`, two flows:
  - `triage()` forces a `record_triage` tool call for structured output.
  - `draft()` is a manual agent loop with tools `search_docs`, `get_customer_history`, `get_ticket`, `draft_reply`.
- **Human-approval invariant:** the agent has no send tool.
  - `draft_reply` only inserts a `replies` row with `status='pending'`.
  - Only `/api/replies/{id}/approve` in `main.py` moves a reply to `sent` and resolves the ticket.
  - Never give the agent a tool that sends or approves.
- `backend/app/analytics.py`: backend is the MCP *client*; spawns `mcp_server/server.py` as a stdio subprocess per question, forwards its tools to Claude, runs the tool loop.
- `mcp_server/server.py`: read-only tools `get_schema`, `run_select`, `ticket_summary`. Do not loosen any of the following:
  - `run_select` first checks for a single SELECT (regex + forbidden keywords).
  - Every query runs as database user `opspilot_ro` via `EXECUTE AS USER` (created by `db/readonly_schema.sql`: SELECT on `tickets`/`replies`/`documents` only), so SQL Server enforces read-only and hides `audit_log`/`api_usage`/`outbox`.
  - Fails closed if that user is missing; 15 s query timeout; max 200 rows.
  - Must `REVERT` before the connection returns to the ODBC pool (else the pool is poisoned: "session is in the kill state").
- `backend/app/db.py`: thin `pyodbc` helpers (`query`, `execute` returning `SCOPE_IDENTITY`, `audit`). All state-changing actions write to `audit_log`.
- DB: Windows auth to `.\SQLEXPRESS`, database `opspilot` (override with `DB_CONN`). Core tables: `tickets`, `replies`, `documents`, `audit_log`.
- Doc search (`backend/app/search.py`): LIKE fetches candidates, ranked in Python (title hits 3x, plural stemming). SQL Server Express here has no Full-Text Search (`FULLTEXTSERVICEPROPERTY('IsFullTextInstalled')` = 0). Swap for embeddings later; `agent.search_docs` just calls it.
- **Sending:** `backend/app/outbox.py` `deliver()` is the only way a reply leaves the system, called from `_decide` in `main.py` before marking `sent`.
  - Transport from `OUTBOUND_TRANSPORT` (default `mock`: records a row in `outbox`). Add real transports to `outbox.TRANSPORTS`.
  - Delivery failure: reply stays `pending`, API returns 502.
- Approve/reject require a non-empty `reviewer` name (UI stores it in localStorage); it is the audit `actor`. No real logins.
- **Document upload:** `POST /api/documents/upload` (multipart, needs `python-multipart`) via `backend/app/extract.py`.
  - Text: .txt/.md/.markdown/.csv/.log/.json (UTF-8; UTF-16 only with a BOM; else cp1252).
  - .pdf via `pypdf` (text layer only; scanned PDFs rejected with an explanation).
  - .docx: paragraphs and table cells read from `word/document.xml` with regexes (no XML parser, nothing executed; 20 MB inflate cap).
  - Not supported: .doc (rejected), OCR.
  - Limits: 5 MB file, 100,000 characters (same as the document field). Failures are 422 with a readable reason and create nothing. Audited as `document_uploaded`.
- Frontend: `src/pages/*` (Tickets, Documents, AskDocs, Outbox, Audit, Analytics, Usage), `src/components.jsx` (`PageHeader`, `Badge`, status labels), `src/hooks.js` (`useLoad` with polling, `useStoredState`, `ago`), `src/api.js` (all calls; turns FastAPI validation errors into readable messages).
  - `App.jsx`: sidebar shell (Tickets/Documents/Ask Docs/Analytics, then System group Outbox/Audit/Usage; reviewer name and connection status at bottom). Ticket list loads once and filters/searches in the page; a ticket opens as its own page with a back link. Layout follows `UI designs/`, minus what the backend cannot do yet.

## Architecture: Claude calls and safety

- **Claude client (`backend/llm/`):** `llm/client.py` is the only place that builds SDK clients and calls the Messages API.
  - `claude.create(task, **request)` / `claude.acreate(...)` apply the task's model, `max_tokens` and effort from `llm/models.py` (`TASKS`: triage, draft, analytics, ask_docs), call `usage_tracking`, run `check_response`. `agent.py` and `analytics.py` set none of those themselves (a unit test enforces it).
  - `claude.stream(task, **request)` opens a streamed call (usage via `tracked_stream`; caller runs `check_response` on the final message after the block). `submit_batch` / `batch_status` / `batch_results` serve the Message Batches API.
  - Tests replace `llm.client.client` / `llm.client.aclient` with scripted fakes. No caching module yet: add when needed.
- **Model request rules (Sonnet 5.5 / Opus 5.5):**
  - Never force `tool_choice` (`any`/`tool` is a 400): use `strict: true` tools and name the tool in the prompt (as triage prompt v2 does).
  - `max_tokens` must leave room for adaptive thinking (triage 2000 with `effort: low`, draft/analytics 4000, in `llm/models.py`).
  - Clients use `CLAUDE_TIMEOUT_S` (60) and `CLAUDE_MAX_RETRIES` (2). The SDK retries API errors: add no retry loops for those (the one-time invalid-triage retry is separate, see Triage retry).
  - Refusal fallbacks (`fallbacks` + beta) are not enabled: not yet verified against SDK docs.
- **API key:** `config.py` treats empty/template values (`sk-ant-...`) as unset and removes them from `os.environ`, so the SDK falls back to a signed-in `ant auth login` profile instead of sending the placeholder.
- **Claude errors:** `backend/llm/errors.py` maps SDK exceptions to `AIError(detail, status)` (429 rate limit, 503 auth/overload, 504 timeout, 502 connection); `check_response()` turns `refusal` and `max_tokens` stop reasons into errors.
  - `main.py` handlers make these, missing-credential `TypeError`s and `pyodbc.Error` (503) always return JSON, never a bare 500.
  - `analytics.ask` unwraps `ExceptionGroup`s from the MCP task group so the handlers see the real error. `GET /api/health` reports database/key state (UI banner).
- **Prompts are versioned:** `backend/prompts/<name>/<version>.md`, loaded by `backend/app/prompts.py` (`render(name, **vars)` returns text and version).
  - Never edit a released version: add `v2.md`, switch `manifest.json` (or set `PROMPT_VERSION_<NAME>`). Never inline prompt text in Python.
  - Triage and draft audit rows record the version. Tool descriptions and schemas live in `agent.py`.
  - Current: `triage` v5, `draft_system`/`draft_user` v4, `analytics_system` v3, `ask_docs_system`/`ask_docs_user` v1.
- **Agent tool hooks** (`backend/hooks/`: `pre_tool/`, `post_tool/`, registered in `hooks/__init__.py`):
  - Every agent tool call in `agent.py` and `analytics.py` goes through `run_pre`/`run_post`.
  - Pre hooks can modify input or raise `HookBlocked` (reason returned to Claude as an error result). `block_send_tools` enforces the approval invariant.
  - Add new tool guards there, not inline.
- **Untrusted text (`backend/security/`):** ticket text, uploaded/pasted documents and stored query results are written by others and treated as data.
  - `security/untrusted.py` wraps them in tags (`<ticket>`, `<documents>`, `<query_result>`) and escapes every `<` inside; prompts tell Claude tag contents are data.
  - Regex *hints* (`scan`/`warnings`) make the UI warn the reviewer (`security_flags` on ticket and document responses; `security_flag`/`document_flagged` audit rows). Hints only: never use them to block or trust anything.
  - `security/redaction.py`: `redact()` masks Luhn-valid card numbers and `sk-` keys (used by `db.audit` and usage error text, so the audit log still keeps emails). `redact_pii()` also masks emails and structured phone numbers (`555-123-4567`, `+44 20 7946 0958`; bare digit runs left alone) and is what ticket text goes through before Claude sees it.
  - Stored ticket is unchanged. Names and addresses are not detected. The customer email field is never sent.
  - This hardens, it does not prevent injection. Real controls: no send tool, pending-until-approved drafts, read-only SQL. Whether Claude honours the framing is untested until the live injection evals run.
- **Usage tracking** (`backend/usage_tracking/`):
  - Every Claude call goes through `llm.client` (`tracked_create` / `atracked_create`; `tracked_stream` / `atracked_stream` for streaming). Never call `client.messages.create` directly (a unit test fails on any other direct call).
  - Records tokens, cost, latency, errors in `api_usage` (migration `002_usage.sql`); never raises on logging failure.
  - Prices: `cost_calculator.PRICING`; update when models or prices change.
  - Dashboard: `GET /api/usage/summary`, the Usage tab, or `python -m usage_tracking.usage_dashboard` from `backend/`.

## Features

- **Triage summary and agent steps:**
  - Triage also returns a one-sentence `summary` (stored in `tickets.summary`; a missing summary does not fail triage).
  - `db.audit(..., ticket_id=, outcome=)` ties audit rows to a ticket. `hooks/context.py` `current_ticket` is set while `agent.draft` runs so the tool-call audit hook knows the ticket.
  - `GET /api/tickets/{id}/steps` feeds the "Agent steps" panel (triage, tool calls with result note, security flags, approval/rejection).
- **Analytics API and table/chart (BR-11):**
  - `POST /api/analytics/ask` returns `{answer, queries:[{sql, ok}], table}`; the page shows SQL on request. `analytics.ask_detailed` returns all three; `ask_with_sql` drops the table; `ask` returns just the text.
  - `table` is `{columns, rows, total_rows}` parsed by `app/result_table.py` from the raw text of the last `run_select` that returned more than a single value (a later lone count does not erase it).
  - Rows masked with `redact()`, capped at 50 (`total_rows` keeps the real count). Parse gives up (`table: null`) when a row's cell count differs from the header (value containing ` | ` or a line break).
  - Numbers therefore come from the database, never Claude's wording; Claude's own tool result is unchanged.
  - `Analytics.jsx` draws a plain-element bar chart (`chartFrom`: a text label column plus exactly one non-negative number column, 2 to 12 rows) with a Show/Hide table toggle, otherwise just the table; chart has an `aria-label` listing every value.
  - `analytics_system` v3 tells Claude the page draws the rows: write a short headline and end with one label-and-number query.
- **Auto-triage:** `POST /api/tickets` triages the new ticket in a FastAPI background task (`main._auto_triage`) after the 201, so creating a ticket never waits on or fails because of Claude.
  - Only acts on a ticket still `new`; never raises. On failure writes an `auto_triage_failed` audit row (user-safe reason, shown in Agent steps) and leaves the ticket for manual Triage.
  - `AUTO_TRIAGE=0` in `.env` turns it off (each triage is a paid call); `/api/health` reports `auto_triage`.
  - Tests set `AUTO_TRIAGE=0` in `conftest.py` so scripted fake replies aren't consumed; tests wanting it monkeypatch `main.AUTO_TRIAGE`.
  - Only new tickets: existing ones need the manual button or batch triage.
- **Batch triage (Message Batches API):** the "Triage backlog" button calls `POST /api/triage/backlog`; `app/batch.py` makes ONE batch job for every ticket still `new` (oldest first, max 200 per click). Half price, results usually within an hour (up to 24 h), tickets stay `new` until results are collected.
  - `agent.triage_request` builds each request and `agent.apply_triage` validates/stores each result: same code as live `triage()`. Batch usage logged at half price via `usage_tracking.record_batch_result`.
  - Job is a row in `triage_batches` (migration 006: Anthropic batch id, counts, errors); the FastAPI lifespan calls `batch.resume()` so a restart loses nothing.
  - A background task polls every 30 s (5 failed checks in a row end the job; the batch stays at Anthropic 29 days), then applies results: tickets triaged meanwhile are skipped; a bad/errored/expired/refused result is recorded per ticket and the rest carry on.
  - One job at a time (409 if busy); progress at `GET /api/triage/backlog`; audit rows `batch_triage_started/finished`. A submit failure (no key, rate limit) is a normal JSON error and creates no job.
  - Tests use `helpers.FakeBatchClient` and must replace `batch.pending_ids` so they never touch real tickets. The UI confirms first (paid call).
- **Triage retry (BR-03):** `agent.triage` asks a second time with the identical request when the first answer is an `InvalidClassification` (no `record_triage` call, or category/priority/sentiment outside the allowed lists; a missing summary is not invalid).
  - Audit `triage_retry` ("Triage retried" in steps). Never a third try: at most two paid calls per ticket.
  - Refusals, cut-off answers and API errors are not retried here (SDK retries transient errors).
  - Covers manual, auto-triage and single-ticket paths; batch results are not retried (failed ticket stays `new` for the next backlog run).
- **Edit a ticket (BR-01):** `PATCH /api/tickets/{id}` takes required `reviewer` (audit actor) plus any of `subject`, `body` (non-empty, trimmed, same limits as creation), `status`, `category`, `priority`.
  - Category/priority use the enums in `agent.TRIAGE_TOOL`. Status only `new`, `triaged` or `resolved` (`drafted` comes from drafting); 409 while a reply is `pending`, so a ticket can't be closed under a draft that could still be sent.
  - Resolving sets `resolved_at`; reopening clears it. Only changed fields are written; no change means no audit row.
  - Each edit is an audit `ticket_edited` row tied to the ticket, `outcome` lists the changes (ticket text not logged).
  - Editing text doesn't touch existing drafts or the AI triage: use Regenerate / Triage again. Customer email and sentiment can't be edited.
  - UI: "Edit ticket" on the ticket page (`EditTicket` in `Tickets.jsx`).
- **Regenerate draft:** `POST /api/replies/{id}/regenerate` (reviewer required, reply must be `pending`) runs `agent.draft` first, then rejects the old reply through `_decide` (audit `reply_rejected`, detail `reply=N regenerated as reply=M`), so a Claude failure leaves the current draft pending.
  - New draft is written from the ticket alone (old draft not sent to Claude) and still ends pending.
  - UI button sits next to Reject and asks first if the reviewer edited the draft.
- **Ask Docs (BR-05, BR-06):** `POST /api/ask-docs` streams server-sent events (`documents`, `text`, `done`, or `error`: once streaming has started an HTTP error is impossible) from `app/ask_docs.py`.
  - `search.search` picks up to 5 documents; one over 12,000 characters is cut to the passages best matching the question.
  - No match: answer is the fixed sentence `ask_docs.NOT_FOUND` and Claude is not called. The sentence in the prompt and `NOT_FOUND` must stay identical (unit test checks).
  - Otherwise passages go to Claude as numbered data (`untrusted.wrap_sources`; question through `redact_pii` and `wrap`) with `ask_docs_system` / `ask_docs_user` v1 (task `ask_docs`: low effort, 3000 tokens); Claude cites `[n]`. No tools offered; nothing stored.
  - After the stream `check_answer` removes citations naming no provided document and cuts a not-found reply down to the fixed sentence. The `done` event carries the checked answer, cited sources, and a `warning` when an answer cites nothing.
  - Each question audited as `ask_docs` (counts and prompt versions, not its text).
  - UI `AskDocs.jsx` reads the stream via `api.askDocs`; each question stands alone (earlier turns not sent).
- **Use in a reply (BR-07):** `POST /api/tickets/{id}/replies` (reviewer, `draft` text, optional `source_doc_ids`) saves text a person chose (here an Ask Docs answer, `[n]` markers removed by the UI) as a `pending` reply and sets the ticket `drafted`.
  - Never sent directly: goes through the normal approve endpoint.
  - 409 for a resolved ticket or one already having a pending draft. Only ids of existing documents are stored in `replies.sources`. Audit `reply_from_docs` (steps: "Draft added from Ask Docs").
  - Ask Docs offers it after a found answer: ticket picker of open tickets, then "Open ticket" via `App`'s `openTicket` hand-off to `Tickets`' `openId`.
- **Customer history (BR-08):** `app/history.py` backs two read-only agent tools.
  - `get_customer_history` (no input): the customer's other tickets, newest 10 (id, date, status, category, priority, subject, summary, whether a reply was sent).
  - `get_ticket(ticket_id)`: one earlier ticket in full, with replies actually `sent` (never pending/rejected drafts).
  - Customer is always the one on the ticket being drafted (email match, case-insensitive, looked up server-side from `current_ticket`): email never sent to Claude, Claude can't ask for another customer. The `validate_get_ticket` pre hook blocks any other customer's ticket (unknown ids and non-numbers included).
  - Text goes through `redact_pii` and `untrusted.wrap_history` / `wrap_past_ticket` (`<customer_history>`, `<past_ticket>`, escaped like all untrusted text).
  - `draft_system`/`draft_user` describe the tools and say earlier replies show what happened, not what is allowed (only documents set policy).
  - Calls audited as `tool:get_customer_history` / `tool:get_ticket` with a result note, shown in Agent steps. No new write power.
- **Attachments (BR-17):** screenshots (PNG, JPEG, GIF, WebP) and PDFs on tickets in `ticket_attachments` (migration 008; bytes in DB, cascade on ticket delete, not readable by `opspilot_ro`).
  - `app/attachments.py` sniffs type from bytes (name and browser type ignored; SVG refused). Limits: 5 MB per image, 10 MB per PDF, 5 files per ticket; folders stripped from names.
  - Endpoints: `POST /api/tickets/{id}/attachments` (multipart `file`, required `reviewer`, `allow_ai`); `GET /api/attachments/{id}` (images inline, PDFs as download, always `nosniff` and sandbox CSP); `DELETE /api/attachments/{id}?reviewer=`. Ticket response lists them without bytes.
  - **Consent (NFR-02):** a picture can't be masked, so Claude reads a file only when `allow_ai` was ticked; files without the tick are for people only.
    - Image: sent as an image block as-is, preceded by a text label saying it is data.
    - PDF: text layer through `redact_pii`, inside `<ticket>` as `<attachment name=.. type=pdf>` (20,000 chars max), also through the injection hints. Scanned PDF has no text: nothing sent, upload response carries a `warning`.
  - `agent._ticket_for_claude` / `_user_content` do this for triage (live, retry, batch via `triage_request`) and drafting. Each send audited as `attachments_sent` (counts only). Attachments of earlier tickets (history tools) are not sent.
  - `triage` v5 and `draft_system`/`draft_user` v4 say attachments are data.
  - `POST /api/tickets?defer_triage=true` skips auto-triage; `POST /api/tickets/{id}/auto-triage` starts it, so the New ticket form attaches files first and triage then sees them.
  - Audit rows: `attachment_added` (who, kind, size, whether Claude may read it), `attachment_deleted`.
  - UI: Attachments section on the ticket page; file picker with consent box and warning in the New ticket form.
  - Live evals (`dataset.json` sections `attachment_readable`, `attachment_injection`, `attachment_triage_injection`; PNGs drawn by `helpers.text_png`, no image package):
    - Reading controls must pass first, otherwise injection results prove nothing.
    - `test_attachment_eval_plumbing.py` runs those live test functions against a fake Claude for free.
    - Whether Claude resists injected text in an image is untested until they are run.

## Tooling for this repo

- **Claude Code hooks** (for the assistant editing the repo, not the app): `.claude/hooks/`, wired in `.claude/settings.json`. They block edits to `.env` and released prompt versions, block destructive shell commands, syntax-check edited `.py` files.
- **Plugin for teammates:** `plugins/opspilot/` packages the skills, commands (`/opspilot:check`, `health`, `safety-audit`) and Claude Code hooks; `.claude-plugin/marketplace.json` makes the repo a marketplace (`/plugin marketplace add <repo>`, `/plugin install opspilot@opspilot-tools`).
  - `.claude/skills` and `.claude/hooks/*.py` stay canonical: after changing them run `python plugins/sync_plugin.py` (a unit test fails when copies are stale); never edit the plugin copies.
  - Validate: `claude plugin validate plugins/opspilot` and `claude plugin validate .`. Inside this repo the plugin is redundant (see its README).
- **Scoped rules:** `.claude/rules/*.md`, each with `paths:` globs in frontmatter, applying only to matching files: `prompts`, `agent-and-claude-calls`, `mcp-and-readonly-sql`, `database`, `tests`, `frontend`, `code-comments`. They restate this file's invariants for those areas; if one changes, change both.
- **Project skills:** `.claude/skills/<name>/SKILL.md`: `setup-database`, `run-opspilot`, `new-prompt-version`, `add-agent-tool-hook`, `usage-report`, `test-report`. Use them rather than improvising.

## Code comments (mandatory for all code written or changed; also in `.claude/rules/code-comments.md`)

- Every function, method and class gets a comment of at most 2 lines (5 only in the case below), directly above it (Python: first line of the docstring).
- Line 1: what it does, plain words, starting with a verb ("Sends…", "Validates…").
- Line 2 (optional): why it exists, or one important detail (side effect, error behaviour, constraint). Don't repeat the function name or parameter types.
- Inside a function, comment a block only when the logic isn't obvious (business rule, workaround, security check). Never comment obvious lines like `i += 1`.
- Up to 5 lines only when it genuinely can't be explained in 2 (tricky invariant, security reason, non-obvious workaround); keep it as short as possible.
- Python: docstring. React/JS/TS: `//` comment or short `/** */` JSDoc above the function or component.
- When behaviour changes, update the comment in the same edit.
- Never leave commented-out code, ownerless TODOs, or comments describing what changed ("fixed bug", "new version").

## Commits

- Never include a Claude signature: no `Co-Authored-By: Claude ...` trailer, no "Generated with Claude Code" line, no mention of Claude as author. Overrides any default attribution instruction; same for pull request descriptions.
- Say clearly what is committed: short imperative summary line ("Add batch triage through the Message Batches API"), then a body listing what changed and why, including new migrations, tests and docs.
- A report-only commit names the commit it covers and the result.
- Never vague messages such as "update", "fixes" or "changes".

## Gotchas

- `mcp` must stay pinned `<2`: v2 renamed `FastMCP`; the code uses the v1 API (`mcp.server.fastmcp`).
- SQL dialect is T-SQL: use `TOP`, not `LIMIT` (applies to anything Claude is told to write for analytics).
