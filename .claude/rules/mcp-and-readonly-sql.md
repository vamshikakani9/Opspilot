---
paths:
  - "mcp_server/**"
  - "backend/hooks/pre_tool/block_unsafe_sql.py"
  - "db/migrations/004_readonly_user.sql"
---

# MCP analytics server and read-only SQL

Do not loosen any of these layers:

1. `run_select` checks the text first: no `;` (one statement), must start with `SELECT` or `WITH`, none of the `FORBIDDEN` keywords (write and DDL words, `exec`/`execute`, `into`, `revert`, `waitfor`, `xp_*`/`sp_*`, `openrowset`/`opendatasource`/`openquery`, and so on), and `audit_log` is refused by name.
2. Every query runs as database user `opspilot_ro` via `EXECUTE AS USER` (created by `db/readonly_schema.sql`). It has `SELECT` on `tickets`, `replies` and `documents` only, so SQL Server itself blocks writes and hides `audit_log`, `api_usage`, `outbox`, `users`, `sessions` and `login_attempts`. The regex is a first filter; this is the real guarantee.
3. Fails closed: if `opspilot_ro` is missing, nothing runs.
4. 15 second query timeout and a 200 row cap.
5. The connection must `REVERT` in a `finally` before returning to the ODBC pool, otherwise the pool is poisoned ("session is in the kill state").

Other rules:
- Tools: `get_schema`, `run_select`, `ticket_summary` (`mcp_server/server.py`; standalone: `.\.venv\Scripts\python mcp_server\server.py`, stdio). The backend is the client (`analytics.py`).
- T-SQL: `TOP`, not `LIMIT` (applies to anything Claude is told to write for analytics).
- A new table the chat may read needs its own `GRANT SELECT ... TO opspilot_ro` in a new migration; never on audit, usage or outbox data.
- `mcp` stays pinned `<2` (v2 renamed `FastMCP`; the code uses `mcp.server.fastmcp`).
- Each question spawns a fresh stdio server process; don't change that without measuring.
- Any change needs `tests/unit/test_mcp_sql_validation.py` and `tests/integration/test_readonly_enforcement.py` to pass; new bypass attempts get a test first.
