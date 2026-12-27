---
description: Check that OpsPilot is set up and running (database, migrations, backend, frontend, Claude credentials)
---

Check the local OpsPilot setup without changing anything, and report each item as OK or a problem with the fix:

1. Migrations: `.\.venv\Scripts\python db\migrate.py --status`. Pending migrations mean `python db\migrate.py` needs running.
2. Backend: `GET http://localhost:8000/api/health`. It reports `database`, `anthropic_key` and `outbound_transport`. A false `anthropic_key` means Triage, Draft and Analytics will return "not configured".
3. Frontend: does `http://localhost:5173` respond?
4. Whether the backend and frontend are running at all; if not, point me to the `run-opspilot` skill and do not start them unless I ask.

Never print or read `.env`. Do not call Claude or run any test that does.
