---
name: run-opspilot
description: Start OpsPilot locally (FastAPI backend on 8000, React frontend on 5173) and confirm it works. Use when asked to run, start, or smoke-test the app.
---

# Run OpsPilot

Prerequisites: database set up (`setup-database` skill) and `ANTHROPIC_API_KEY` set in `.env` (the user edits `.env`; never print or edit it yourself).

1. Backend, from `backend/`, in the background:
   ```
   ..\.venv\Scripts\python -m uvicorn app.main:app --reload --port 8000
   ```
2. Frontend, from `frontend/`, in the background: `npm install` (first time), then `npm run dev`.
3. Smoke test:
   - `GET http://localhost:8000/api/tickets` returns the seeded tickets.
   - `GET http://localhost:8000/api/usage/summary` returns totals.
   - Open http://localhost:5173 to see the Tickets, Analytics and Usage tabs.
4. Calls that reach Claude (triage, draft, analytics) spend real money. Ask the user before running them, and use one ticket, not all.

When finished, stop only the processes you started, by their id.

## Troubleshooting
- Database login or timeout errors: see `setup-database` (`lpc:` prefix, SQLEXPRESS service running).
- `mcp.server.fastmcp` import error: `mcp` must stay pinned `<2`.
- 503 "Claude is not configured": no real key. Add `ANTHROPIC_API_KEY` to `.env` (the user does this) or have them run `ant auth login`, then restart the backend. `GET /api/health` shows `anthropic_key`; the UI shows a yellow banner.
- Analytics says the read-only database user is unavailable: run `python db\migrate.py` (see `setup-database`).
