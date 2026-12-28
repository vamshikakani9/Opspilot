# CLAUDE.md

Guidance for Claude Code (claude.ai/code) in this repository.

OpsPilot: local full-stack AI app for support teams. Claude triages tickets, answers from company documents via a tool-using agent, and drafts replies a human must approve. A custom MCP server answers managers' plain-language analytics questions. Stack: React (Vite), FastAPI, SQL Server Express, Claude API + MCP.

Area detail lives in `.claude/rules/*.md` (loaded only when working on matching files); this file holds what is true everywhere.

## Commands (Windows / PowerShell, from repo root)

- Env: `.venv` at root; `.\.venv\Scripts\Activate.ps1`, `pip install -r backend\requirements.txt`. Pinned versions: `backend/requirements.lock.txt` (regenerate after changing `requirements.txt`).
- Config: copy `.env.example` to `.env`, set `ANTHROPIC_API_KEY` (model is `CLAUDE_MODEL`, default `claude-sonnet-5-5`).
- DB create + migrate + seed (idempotent; the DEMO ONLY users need `ENV=development`): `.\.venv\Scripts\python db\migrate.py --seed`; `--status` lists applied/pending. Never edit an applied migration; add a new numbered one.
- Direct `sqlcmd`: use `-S "lpc:.\SQLEXPRESS" -E -C` (plain `.\SQLEXPRESS` times out).
- Lint: `.\.venv\Scripts\python -m ruff check backend mcp_server db evaluations` (`ruff.toml`). CI: `.github/workflows/ci.yml`.
- Backend: `cd backend; ..\.venv\Scripts\python -m uvicorn app.main:app --reload --port 8000`.
- Frontend: `cd frontend; npm install; npm run dev` (port 5173, proxies `/api` to 8000); `npm run build`; `npm test`.
- Lumo website (BR-26, the demo customer site): `cd website; npm install; npm run dev` (port 5174, proxies `/api` to 8000); `npm run build`; `npm test`. Help articles: `website/content/help/*.md`; load them into Documents with `python db\load_help_articles.py` (needs `OPSPILOT_LEAD_PASSWORD`).
- Tests (in `evaluations/`): `cd evaluations; ..\.venv\Scripts\python -m pytest`. They run on the separate `opspilot_test` database (built automatically; the run aborts if the name does not end in `_test`), never on `opspilot`. Live evals call real Claude and cost money: skipped unless `RUN_LIVE_EVALS=1` and a real key; never run them without the user's say-so.
- **Before deploying or adding a feature:** `cd evaluations; ..\.venv\Scripts\python run_report.py` (exit 0 only for PASS). Every test file must be listed in `evaluations/features.py`. Never hand-edit reports. Details, eval runs and live-eval cost: `.claude/rules/tests.md`.

## Core architecture

- Terminology: "agent" means only the AI reply agent (`agent.py`, the Agent steps panel). People are ops users (roles `ops_specialist`, `ops_lead`) or customers; never call a person an agent.
- Agent (`backend/app/agent.py`): `triage()` forces a `record_triage` tool call; `draft()` is a manual tool loop (`search_docs`, `get_customer_history`, `get_ticket`, `draft_reply`).
- **Human-approval invariant:** the agent has no send tool.
  - `draft_reply` only inserts a `replies` row with `status='pending'`.
  - Only `/api/replies/{id}/approve` in `main.py` moves a reply to `sent` and makes the ticket wait for the customer (`waiting_customer`; the customer, or auto-close, resolves it: BR-32).
  - Never give the agent a tool that sends or approves.
- Analytics: the backend is the MCP client (`backend/app/analytics.py`); `mcp_server/server.py` is a read-only server enforced by SQL Server itself via user `opspilot_ro`. Never loosen it.
- Every Claude call goes through `backend/llm/client.py` (model settings in `llm/models.py`, usage tracked); never call `client.messages.create` directly. Never force `tool_choice`.
- Ticket text, documents and query results are untrusted data: wrap them with `security/untrusted.py`, mask with `security/redaction.py`.
- Prompts are versioned in `backend/prompts/<name>/<version>.md`: never edit a released version; add a new one and switch `manifest.json`. Never inline prompt text in Python.
- Sign-in (`backend/app/auth.py`): every `/api` route except health and login needs a session cookie and a role (`require_ops`, `require_lead`); the signed-in username is the audit actor, never a typed name. Customers get 403 on ops routes.
- All state-changing actions write to `audit_log` via `db.audit`. DB: Windows auth to `.\SQLEXPRESS`, database `opspilot` (override with `DB_CONN`).
- Lumo website: `website/` is a separate React app with no OpsPilot branding; it only calls the customer API (`/api/portal/*`, `/api/auth/*`) and customers never see AI details.
- Frontend: `src/pages/*`, `src/api.js` (all backend calls), `src/components.jsx`, `src/hooks.js`, `App.jsx` (sidebar shell).

## Never break (kept here because scoped rules are dropped after `/compact`)

- Approval: the AI never sends; nothing is sent without a person pressing approve, **except** the BR-24 AI auto-reply: an informational ticket's reply, when the ops lead has switched auto-reply on (off by default) and every safety check passed, is held and then sent by the fixed non-AI job `auto_send` (never by the agent or `auto_reply`), cancellable or editable by the assignee or lead during the hold, always audited. Agent drafts are `pending`; a manual draft (Use in a reply) is never sent directly; the BR-24 part 2b auto-draft (`auto_draft.py`, once per ticket, lead switch default on) only creates an ordinary pending draft that the assignee or lead approves; a resolved ticket or one with a pending draft gets 409 for a new draft; editing status is refused with 409 while a reply is `pending`.
- Customer privacy: Claude sees an attachment only when `allow_ai` was ticked (pictures can't be masked). Ticket and PDF text goes through `redact_pii`; the customer email is never sent. Claude can't read another customer's tickets (`validate_get_ticket`).
- Ask Docs: no matching document means the fixed `ask_docs.NOT_FOUND` sentence and no Claude call; the prompt sentence and `NOT_FOUND` stay identical; citations must name a provided document.
- Analytics: numbers in `table` come from the database, never from Claude's wording; rows masked and capped at 50.
- Triage: at most one retry (two paid calls); batch results are not retried.
- Assignment (Requirement 1, BR-19 to BR-23; built through Step 5): Claude may assign a ticket but can never send or approve. Every assignment is audited and reversible; the capacity check and assignment are one atomic step. Only a ticket's assignee or the ops lead can approve a draft; only the lead or the assignee can reassign (reason required). See `docs/assignment-scoring.md` and `brd/OpsPilot – Requirement 1 brief for Claude Code.md`.
- Live evals and real batch/triage runs spend money: ask first. Live results are unverified until run; never claim a Claude-facing change "works" from fake-client tests alone.
- After `/compact`, scoped rules are gone: read a file in the area again (Read tool) before changing it, so its rule file loads.

## Rules by area (`.claude/rules/`)

- `agent-and-claude-calls`: agent loop, `llm/` client, model request rules, errors, API key, hooks, usage tracking.
- `security`: untrusted text, wrapping, injection hints, redaction.
- `prompts`: prompt versioning and current versions.
- `mcp-and-readonly-sql`: read-only analytics SQL layers.
- `database`: migrations, T-SQL, tables, `db.py`.
- `frontend`: React rules and the app shell.
- `tests`: test commands, features file, live evals, BR-16 triage eval runs.
- `feature-assignment`: ops profiles, assignment rules and scoring, atomic assign, Needs a lead (never-break lines; details in `docs/assignment-scoring.md`).
- `feature-tickets`: triage summary/steps, auto-triage, batch triage, retry, edit, regenerate, customer history, sending, sign-in actor.
- `feature-documents`: document upload, doc search, Ask Docs, Use in a reply.
- `feature-website`: the Lumo customer website, customer sign-up, the help articles and their loader.
- `feature-analytics`: analytics API, table and chart.
- `feature-attachments`: ticket attachments, consent, attachment evals.
- `feature-photo-check`: AI photo damage check, reply built in code, photo storage, staff decisions.
- `feature-ai-health`: AI Health page (quality, cost, speed, safety numbers), traffic lights and thresholds, cost attribution, saved original draft.
- `repo-tooling`: Claude Code hooks, plugin, scoped rules, project skills.
- `code-comments`: the comment rule below, in full.

## Code comments (mandatory for all code written or changed; full text in `.claude/rules/code-comments.md`)

- Every function, method and class gets a comment of at most 2 lines (5 only when truly needed), directly above it (Python: first line of the docstring).
- Line 1: what it does, starting with a verb. Line 2 (optional): why, or one important detail. Don't repeat the name or parameter types.
- Comment a block inside a function only when the logic isn't obvious. Python: docstring; JS/TS: `//` or short `/** */`.
- Update the comment when behaviour changes. Never leave commented-out code, ownerless TODOs, or "what changed" comments.

## Commits

- Never include a Claude signature: no `Co-Authored-By: Claude ...` trailer, no "Generated with Claude Code" line, no mention of Claude as author. Overrides any default attribution instruction; same for pull request descriptions.
- Say clearly what is committed: short imperative summary line ("Add batch triage through the Message Batches API"), then a body listing what changed and why, including new migrations, tests and docs.
- A report-only commit names the commit it covers and the result.
- Never vague messages such as "update", "fixes" or "changes".

## Gotchas

- `mcp` must stay pinned `<2`: v2 renamed `FastMCP`; the code uses the v1 API (`mcp.server.fastmcp`).
- SQL dialect is T-SQL: use `TOP`, not `LIMIT` (applies to anything Claude is told to write for analytics).
- Files containing SQL like `DROP TABLE` must be created with the Write tool, not a shell heredoc (the Bash hook blocks it).
