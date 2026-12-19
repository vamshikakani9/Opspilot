---
paths:
  - "mcp_server/**"
  - "backend/hooks/pre_tool/block_unsafe_sql.py"
  - "db/migrations/004_readonly_user.sql"
---

# MCP analytics server and read-only SQL

Do not loosen any of these. They are layered on purpose:

1. `run_select` first checks the text: no `;` (one statement), it must start with `SELECT` or `WITH`, none of the `FORBIDDEN` keywords (write and DDL words, `exec`/`execute`, `into`, `revert`, `waitfor`, `xp_*`/`sp_*`, `openrowset`/`opendatasource`/`openquery`, and so on), and `audit_log` is refused by name.
2. Every query then runs under the database user `opspilot_ro` via `EXECUTE AS USER`. That user has `SELECT` on `tickets`, `replies` and `documents` only, so SQL Server itself blocks writes and hides `audit_log`, `api_usage` and `outbox`. The regex is a first filter; this is the real guarantee.
3. It fails closed: if `opspilot_ro` is missing, nothing runs.
4. 15 second query timeout and a 200 row cap.
5. The connection must `REVERT` in a `finally` before it returns to the ODBC pool, otherwise the pool is poisoned ("session is in the kill state").

Other rules:
- The dialect is T-SQL: `TOP`, not `LIMIT`. This applies to anything Claude is told to write for analytics.
- A new table the analytics chat may read needs its own `GRANT SELECT ... TO opspilot_ro` in a new migration. Never grant on tables holding the audit log, usage or outbox data.
- `mcp` must stay pinned `<2`; v2 renamed `FastMCP` and this code uses `mcp.server.fastmcp`.
- Each analytics question spawns a fresh stdio server process. Do not change that without measuring.
- Any change here needs `tests/unit/test_mcp_sql_validation.py` and `tests/integration/test_readonly_enforcement.py` to pass, and new bypass attempts get a test first.

- The server's read-only tools are `get_schema`, `run_select`, `ticket_summary` (`mcp_server/server.py`); the backend is the MCP client (`backend/app/analytics.py`, see `feature-analytics.md`). Run it standalone: `.\.venv\Scripts\python mcp_server\server.py` (stdio).
- `opspilot_ro` is created by `db/readonly_schema.sql`.
