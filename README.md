# OpsPilot

A local, full-stack AI app that helps support teams handle tickets faster.

- **Claude analyses** each ticket (category, priority, sentiment, one-line summary).
- **A tool-using agent** answers from your company documents and **drafts a reply**.
- **A person approves every reply** before anything is sent. The agent has no tool that can send.
- **A custom MCP server** lets managers ask analytics questions about the database in plain language.

Stack: React (Vite) frontend, FastAPI backend (Python), SQL Server database, Claude API + MCP.

```
 browser (React)  ──/api──▶  FastAPI backend ──▶ SQL Server (tickets, replies, documents, audit_log, outbox, api_usage)
                                  │
                                  ├─ agent.py ───────▶ Claude API   (triage, search_docs + draft_reply tools)
                                  │     └─ hooks/    pre/post-tool guards: block send tools, validate drafts, audit
                                  └─ analytics.py ───▶ Claude API ⇄ MCP server (read-only SQL as db user `opspilot_ro`)
                       every Claude call is wrapped by usage_tracking/ (tokens, cost, latency, errors)
```

## Quick start (Windows)

Prerequisites: Python 3.12, Node 22+, SQL Server (Express is fine) with ODBC Driver 18.

```powershell
# 1. Python environment
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt

# 2. Configuration
copy .env.example .env          # then put your ANTHROPIC_API_KEY in .env (see "Without a key" below)

# 3. Database: creates it, applies migrations, loads demo data and the DEMO ONLY users (safe to re-run;
#    the users need ENV=development, which .env.example sets). Sign in as anita.ops, sara.lead, ... (see brd/)
python db\migrate.py --seed

#    Tests use their own database, opspilot_test, which they create and fill themselves (or: python db\migrate.py --test-db)

# 4. Backend (terminal 1)
cd backend
..\.venv\Scripts\python -m uvicorn app.main:app --reload --port 8000

# 5. Frontend (terminal 2)
cd frontend
npm install
npm run dev                     # open http://localhost:5173
```

`.env` settings: `ANTHROPIC_API_KEY`, `CLAUDE_MODEL` (default `claude-sonnet-5-5`), `DB_CONN` (default: Windows
auth to `.\SQLEXPRESS`, database `opspilot`), `OUTBOUND_TRANSPORT` (default `mock`), `CLAUDE_TIMEOUT_S`,
`CLAUDE_MAX_RETRIES`.

**Without a key:** the app starts and tickets, documents, outbox, audit log and usage all work. Ticket analysis, drafting and
analytics return a clear "Claude is not configured" error, and the UI shows a banner. Leaving the key unset (or as the
`sk-ant-...` placeholder) also lets a signed-in `ant auth login` profile work.

**SQL Server note:** if `sqlcmd` times out connecting to `.\SQLEXPRESS`, prefix the server with `lpc:`
(`sqlcmd -S "lpc:.\SQLEXPRESS" -E -C ...`). Python uses ODBC and is unaffected.

## What's in the repo

| Path | What it is |
|---|---|
| `backend/app/` | FastAPI app: `main.py` (API), `agent.py` (triage + draft agent), `analytics.py` (MCP chat), `search.py`, `extract.py` (file upload to text), `outbox.py`, `prompts.py` |
| `backend/llm/` | The one place Claude is called: `client.py` (calls + usage + stop-reason checks), `models.py` (model, max_tokens, effort per task), `errors.py` (SDK errors to clear HTTP errors) |
| `backend/security/` | Untrusted text handled as data: tag wrapping, injection hints for the reviewer, card and secret redaction |
| `backend/prompts/` | Every prompt sent to Claude, versioned as `<name>/vN.md`; `manifest.json` picks the active version |
| `backend/hooks/` | Pre/post-tool hooks wrapped around every agent tool call |
| `backend/usage_tracking/` | Token counting, cost calculation, usage logging and the usage dashboard |
| `mcp_server/` | The analytics MCP server (read-only) |
| `db/` | `migrations/NNN_*.sql`, `migrate.py` (runner), `seed.sql` (demo data), `seed_demo_users.py` (DEMO ONLY accounts) |
| `frontend/` | React UI: Tickets, Documents, Ask Docs, Outbox, Audit, Analytics, Usage |
| `evaluations/` | Unit, integration and AI-quality tests; see `evaluations/README.md` |
| `.claude/` | Claude Code hooks and project skills for working on this repo |
| `CLAUDE.md` | Architecture notes and conventions for Claude Code |

## Safety design

- **Human approval is structural, not a prompt.** The agent's only write tool saves a `pending` draft. Only the
  approve endpoint releases a reply, through `outbox.deliver()`. A hook rejects any agent tool named send/approve/publish.
- **Analytics is read-only at the database.** Queries run under a login-less database user with `SELECT` on three
  tables, after a single-statement SELECT check.
- **Customer and document text is treated as data.** It is wrapped and escaped before Claude sees it, card numbers and keys are removed from what is sent and logged, and the reviewer sees a warning on tickets or documents that look like instructions to the AI. This reduces injection risk; it does not remove it, which is why the human approval step exists.
- **Everything is auditable.** Triage, tool calls, drafts, approvals and document changes are in `audit_log`,
  with the prompt version used.
- **Claude failures are handled.** Rate limits, timeouts, refusals and truncated answers return clear errors.

## Development

```powershell
# backend + MCP + database tests (run from evaluations/)
cd evaluations
..\.venv\Scripts\python -m pytest                 # everything that doesn't cost money
..\.venv\Scripts\python -m pytest tests/unit      # fast, needs no database
..\.venv\Scripts\python -m pytest --cov=../backend --cov=../mcp_server --cov=../db

# lint (from the repo root)
.\.venv\Scripts\python -m ruff check backend mcp_server db evaluations

# frontend
cd frontend; npm test; npm run build

# database
python db\migrate.py --status
```

Live AI-quality evals call the real API and cost money, so they are skipped by default. See
`evaluations/LIVE_RUN.md` for the first-run checklist and `evaluations/estimate_live_cost.py` for a cost estimate.

CI (`.github/workflows/ci.yml`) runs lint and unit tests, integration tests against a SQL Server container, and the
frontend tests and build.

### Ops queues and ownership

Specialists open on My queue; the ops lead sees All tickets and Needs a lead (every open ticket nobody owns). Only a ticket's assignee or the ops lead can approve a draft; the lead or the current assignee can reassign it, with a reason. The lead can assign someone over their capacity after a warning.

### Customer portal

Customers sign in (for example `priya.cust`, see the demo users) and see only their own tickets: a four-step status, the team name and replies a person approved. They can raise up to 10 tickets a day (UTC day, shown in local time) with up to 5 files; they tick themselves whether the AI assistant may read the files. Migration 011 adds the link from tickets to customer accounts.

## Changing things safely

- **Prompts:** never edit a released version. Add `vN+1.md` and update `manifest.json` (or try it with
  `PROMPT_VERSION_<NAME>=v2`).
- **Database:** add a new numbered file in `db/migrations/`. Applied migrations are checksummed and cannot be edited.
- **Claude calls:** always go through `llm.client` (which uses `usage_tracking`); change a task's model, token budget or effort in `llm/models.py`. Tests enforce both.
- **Dependencies:** edit `backend/requirements.txt`, then regenerate `backend/requirements.lock.txt`.

## Going live (adding a real Claude key)

Without a key the app runs: new tickets are saved and wait in Needs a lead ("AI analysis not configured"). To switch AI on:

1. Put `ANTHROPIC_API_KEY` in your local environment file yourself and restart the backend.
2. Set a spending limit in the Anthropic Console, and keep `DAILY_AUTO_COST_CAP_USD` low (the day is UTC; 00:00 UTC is 05:30 IST).
3. Run the live evals one group at a time, cheapest first (`evaluations/LIVE_RUN.md`): triage, assignment H1 to H5, injection. If H1 to H5 accuracy is poor, retry with medium effort and record the result.
4. Create 5 real tickets and check the steps panel, the assignee and `cached_tokens` on the second one.
5. Record the results and the cost in the test report.

## Status and known limits

Built and tested against a scripted fake Claude; the real API has not been exercised yet (see
`evaluations/LIVE_RUN.md`). Outbound sending uses a local mock transport (a real one such as SMTP is not wired up).
Documents can be pasted or uploaded (.txt, .md, .csv, .json, .log, and PDFs with selectable text; no Word files or OCR).
People sign in with a username and password (demo users are seeded with `ENV=development`); there is no password reset, SSO or passkey. Document search is keyword ranking, not embeddings
(SQL Server Full-Text Search isn't installed on Express).
Customers see global ticket numbers (sequential ids), which hints at overall volume; a per-customer reference is a later option.
