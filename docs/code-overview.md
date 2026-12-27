# OpsPilot code overview (for a walkthrough)

OpsPilot has two web apps and one backend. **Lumo** (`website/`) is the fictional customer shop where people raise tickets. **OpsPilot** (`frontend/`) is the screen the support team uses. Both talk to one **FastAPI backend** (`backend/`), which stores everything in **SQL Server** and calls the **Claude API** for the AI parts. Line numbers below are from the current `main` and may drift a little.

## 1. Folder tree

```
Opspilot/
├── backend/               FastAPI server (the brain)
│   ├── app/               routes + business logic (main.py, portal.py, agent.py, auto_reply.py ...)
│   ├── llm/               the single door to the Claude API (client, models, errors)
│   ├── security/          untrusted-text wrapping and personal-data masking
│   ├── hooks/             checks that run before/after each agent tool call
│   │   ├── pre_tool/      block send tools, unsafe SQL, bad drafts
│   │   └── post_tool/     audit and trim tool results
│   ├── prompts/           versioned prompt files + manifest.json
│   └── usage_tracking/    token/cost dashboard routes
├── frontend/              OpsPilot app for the support team (React + Vite, port 5173)
│   └── src/ pages/ ...    one file per screen, api.js = every backend call
├── website/               Lumo customer site (React + Vite, port 5174)
│   ├── src/ pages/        sign-up, raise ticket, my tickets, orders, account
│   └── content/help/      help articles (markdown) loaded into Documents
├── mcp_server/            read-only analytics server (MCP) used for manager questions
├── db/                    migrations, seed data, migrate.py, help-article loader
│   └── migrations/        001 to 023, applied in order, never edited afterwards
├── evaluations/           all tests, the test report tool and the AI quality evals
│   └── tests/             unit/ integration/ evaluation/
├── docs/                  decisions.md, assignment-scoring.md, roadmap, this file
├── brd/                   business requirement documents (the "why")
├── plugins/               Claude Code plugin that packages this repo's rules/skills
├── .claude/               rules, skills and hooks for Claude Code itself (not the app)
├── .github/workflows/     ci.yml (lint + tests on every push)
├── UI designs/            design mock-ups (reference only)
├── CLAUDE.md  README.md  DEMO.md   project rules, readme, demo script
└── .env  .env.example     settings (never share .env; .env.example is the template)

Generated, ignore: node_modules/, .venv/, __pycache__/, dist/, .git/, .ruff_cache/, .claude/worktrees/
```

## 2. What each folder is for

### `backend/app/` (the server)
- **Purpose:** every API route and all ticket logic. Customers use `portal.py`, the team uses routes in `main.py`.
- **Key files:**
  - `main.py` – ops routes, the automatic flow `_auto_triage`, approve/reject, startup jobs.
  - `portal.py` – the customer API: raise a ticket, Yes/No on a reply, reopen.
  - `agent.py` – the AI: triage call, drafting loop with tools.
  - `auto_reply.py` / `auto_send.py` – decides and later sends the safe automatic replies.
- **Talks to:** SQL Server (`db.py`), Claude API (through `backend/llm`), the MCP server (`analytics.py` starts it), the two front ends over HTTP (`/api/...`).

### `backend/llm/`
- **Purpose:** the only place that calls Claude, so models, retries, errors and usage tracking are in one spot.
- **Key files:** `client.py` (`create`, `stream`, `submit_batch`), `models.py` (model settings per task), `errors.py` (turns API errors into clear messages).
- **Talks to:** Claude API; writes usage rows to SQL Server.

### `backend/security/`
- **Purpose:** treat ticket text as untrusted and keep personal data away from the AI.
- **Key files:** `untrusted.py` (wraps text, spots injection hints), `redaction.py` (masks emails, card numbers, etc.).
- **Talks to:** used by `agent.py`, `auto_reply.py`, `analytics.py`.

### `backend/hooks/`
- **Purpose:** guard rails around the agent's tools: the AI has no send tool and cannot read other customers' tickets.
- **Key files:** `pre_tool/block_send_tools.py`, `pre_tool/validate_get_ticket.py`, `pre_tool/block_unsafe_sql.py`, `post_tool/audit_tool_call.py`.
- **Talks to:** called by the agent loop in `agent.py`; writes to the audit log.

### `backend/prompts/`
- **Purpose:** every prompt sent to Claude, as versioned markdown (`triage/v8.md`, `draft_system/v5.md` ...). Released versions are never edited.
- **Key files:** `manifest.json` (which version is live), `triage/v8.md`, `auto_reply_system/v2.md`, `assign_examples/v3.md`.
- **Talks to:** read by `backend/app/prompts.py`.

### `frontend/` (OpsPilot, port 5173)
- **Purpose:** the support team's screens: ticket list, ticket page with the AI card and conversation, settings switches, documents, analytics.
- **Key files:**
  - `src/api.js` – every call to the backend in one file.
  - `src/pages/Tickets.jsx` – list and ticket detail.
  - `src/pages/AiReplyCard.jsx` – the automatic-reply card with Cancel/Edit and checks.
  - `src/pages/Settings.jsx` – the lead's switches.
- **Talks to:** backend `/api/*` (Vite proxies to port 8000).

### `website/` (Lumo, port 5174)
- **Purpose:** the demo customer site; customers never see AI details.
- **Key files:** `src/pages/RaiseTicket.jsx`, `src/pages/TicketDetail.jsx` (conversation, Yes/No buttons, plan/address/invoice cards), `src/api.js`, `content/help/*.md` (help articles).
- **Talks to:** backend `/api/portal/*` and `/api/auth/*` only.

### `mcp_server/`
- **Purpose:** answers managers' plain-language analytics questions through a read-only database user.
- **Key file:** `server.py` (tools `get_schema`, `run_select`, `ticket_summary`).
- **Talks to:** SQL Server as user `opspilot_ro`; started by `backend/app/analytics.py` (the backend is the MCP client).

### `db/`
- **Purpose:** build and fill the database.
- **Key files:** `migrate.py` (runs numbered files, tracks them in `schema_migrations`), `migrations/*.sql`, `seed_demo_users.py`, `seed_lumo_data.py` (mock orders/plans/invoices), `load_help_articles.py`, `testdb.py` (test database helper).
- **Talks to:** SQL Server only.

### `evaluations/`
- **Purpose:** automated tests and quality checks, plus dated reports.
- **Key files:** `conftest.py` (builds the test database, shared fixtures), `features.py` (groups tests by feature), `run_report.py` (runs everything and writes the report), `tests/integration/` (most tests).
- **Talks to:** a separate `opspilot_test` database, the backend code, and (only when allowed) the real Claude API for live evals.

### `docs/`, `brd/`
- **Purpose:** the "why". `docs/decisions.md` logs each design decision; `docs/assignment-scoring.md` explains the assignment points; `brd/` holds the requirements.

### `.claude/`, `plugins/`, `.github/`
- **Purpose:** tooling around the repo. `.claude/rules` and `skills` guide Claude Code while editing; `plugins/opspilot` packages them; `.github/workflows/ci.yml` runs lint and tests in CI.

## 3. Follow one ticket

1. **Customer submits** on Lumo: `website/src/pages/RaiseTicket.jsx` → `website/src/api.js` `createTicket` → `POST /api/portal/tickets`.
2. **Saved:** `backend/app/portal.py:305` `raise_ticket` (checks, daily limit, `_insert_if_under_limit` line 279, stores `category_hint`), then queues `main._auto_triage` in the background.
3. **Automatic flow:** `backend/app/main.py:192` `_auto_triage`, which runs these in order:
   1. `agent.py:144` `triage` → Claude's `record_triage` call (prompt `backend/prompts/triage/v8.md`) → `agent.py:176` `apply_triage` saves category, priority, intent, confidence.
   2. `backend/app/auto_assign.py:31` `settle` → `assignment.py:131` `decide` / `assignment.py:200` `assign` pick the person (atomic, audited).
   3. `backend/app/graceful.py:56` `consider` – off-topic, test and rude messages (code only).
   4. `backend/app/auto_reply.py:221` `consider` – runs `run_checks` (line 83); for self-service types uses the fixed reply modules, otherwise `write_reply` (152) and `check_reply` (164).
   5. `backend/app/auto_send.py:30` `hold` – stores the reply as `held`; with hold 0 it sends at once, otherwise the poller `auto_send.py:112` `send_due` sends it after the hold.
   6. `backend/app/auto_draft.py:72` `consider` – if a person must answer, creates a pending draft instead.
4. **Sending:** automatic path `auto_send.py:93` `_send_one` → `outbox.py:20` `deliver`; person path: team reads the draft in `frontend/src/pages/Tickets.jsx`, presses Approve → `main.py:436` `approve` → `main.py:400` `_decide` → `outbox.deliver` → `lifecycle.py:15` `mark_replied` (ticket waits for the customer).
5. **Customer answers:** Yes → `portal.py:231` `confirm` (resolved). No → `portal.py:245` `reopen` → `reopen_flow.py:108` `run`. No answer → `lifecycle.py:39` `close_due` closes it (called by the poller loop, `auto_send.py:147`).

## 4. Where things live

| Topic | File and function |
|---|---|
| AI triage call | `backend/app/agent.py:144` `triage`, `triage_request` (130), `apply_triage` (176); prompt `backend/prompts/triage/v8.md` (+ `triage_system/v2.md`); live version set in `backend/prompts/manifest.json`; all calls go through `backend/llm/client.py` |
| Assignment rules / scoring | `backend/app/assignment.py`: `eligible` (91), `score` (106), `rank` (125), `decide` (131), `validate` (142), `assign` (200), `mark_needs_lead` (257); AI side in `auto_assign.py:31` `settle`; points explained in `docs/assignment-scoring.md` |
| Auto-reply safety checks (BR-24) | `backend/app/auto_reply.py`: `run_checks` (83), `consider` (221), `_reply_problem` (180), `check_reply` (164); thresholds in `config.py` (`AUTO_REPLY_THRESHOLD`, `BLOCKED_TOPIC_PHRASES`, per-customer limit); sender `auto_send.py`; staff-name sign-off check `reply_checks.py:32` `signed_by_staff` |
| Yes/No, auto-close, reopen (BR-32) | `portal.py:231` `confirm`, `portal.py:245` `reopen`; `lifecycle.py` (`mark_replied` 15, `solve_by_action` 26, `close_due` 39); `reopen_flow.py:108` `run` (re-analysis, one AI follow-up); customer buttons in `website/src/pages/TicketDetail.jsx` |
| Self-service actions (Phase A) | Data: `lumo.py` (orders, plans, invoices). Fixed replies: `order_reply.py`, `password_reply.py`, `plan_reply.py`, `address_reply.py`, `invoice_reply.py`. Customer-confirmed actions: `plan_actions.py`, `address_actions.py`, `invoice_actions.py`, `password_reset.py`. Per-action switches: `action_settings.py`. Tables: migrations `017` to `022` |
| Settings switches | Env values in `backend/app/config.py` (`AUTO_TRIAGE`, `AUTO_REPLY_HOLD_MINUTES`, `AUTO_CLOSE_MINUTES`, `REOPEN_DAYS`, `SHOW_AI_REPLY_NOTE`, `AUTO_REPLY_POLLER`, `SIGNUP_RATE_LIMIT_PER_HOUR`). Lead's on/off switches stored in table `app_settings`: `auto_reply.py:52` `is_enabled`, `auto_draft.py:31`, `reopen_flow.py:35`, `action_settings.py:25`; screen `frontend/src/pages/Settings.jsx` |
| MCP server | `mcp_server/server.py` (`get_schema` 53, `run_select` 61, `ticket_summary` 74); client side `backend/app/analytics.py`; read-only user created by `db/migrations/004_readonly_user.sql` |
| Tests and test database | `evaluations/conftest.py` (builds `opspilot_test`, fixtures `make_ticket`, `api`, `customer_api`); `db/testdb.py` (refuses any database not ending in `_test`); `evaluations/features.py`; `evaluations/tests/{unit,integration,evaluation}`; `evaluations/run_report.py` |

## 5. Suggested tabs for a 10-minute walkthrough

1. `website/src/pages/RaiseTicket.jsx` – where a ticket starts (the customer's view).
2. `backend/app/portal.py` – `raise_ticket` (305), `confirm` (231), `reopen` (245).
3. `backend/app/main.py` – `_auto_triage` (192) shows the whole automatic pipeline in 12 lines.
4. `backend/app/agent.py` – `triage` (144) and `apply_triage` (176), with `backend/prompts/triage/v8.md` beside it.
5. `backend/app/auto_reply.py` – `run_checks` (83) and `consider` (221): why a reply is or is not sent automatically.
6. `backend/app/auto_send.py` – `hold` (30), `send_due` (112): the only code that sends without a person; plus `main.py:400` `_decide` for the human path.
7. `frontend/src/pages/Tickets.jsx` (with `AiReplyCard.jsx`) – what the team sees.
8. `evaluations/conftest.py` – how tests get their own database and fake tickets.

Key message to say out loud: **the AI never sends.** A person presses Approve, except informational questions when the lead switches auto-reply on, which only the fixed job `auto_send` may send after a safety check and a hold.
