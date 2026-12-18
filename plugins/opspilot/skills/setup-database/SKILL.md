---
name: setup-database
description: Create or update the OpsPilot SQL Server database (schema, seed data, usage table). Use when the database is missing, a table is missing, or a migration/seed .sql file changed.
---

# Set up the OpsPilot database

Run from the repo root with the project venv. The server is local SQL Server Express (`.\SQLEXPRESS`) with Windows auth (override with `DB_CONN`).

1. Apply migrations (creates the database if missing; safe to re-run):
   ```
   .\.venv\Scripts\python db\migrate.py            # schema only
   .\.venv\Scripts\python db\migrate.py --seed     # plus demo tickets and documents (idempotent)
   ```
2. Check state: `.\.venv\Scripts\python db\migrate.py --status` lists applied and pending migrations.
3. Verify tables:
   ```
   sqlcmd -S "lpc:.\SQLEXPRESS" -E -C -d opspilot -Q "SELECT name FROM sys.tables ORDER BY name" -W
   ```
   Expect `api_usage`, `audit_log`, `documents`, `outbox`, `replies`, `schema_migrations`, `tickets`.

Migrations live in `db/migrations/NNN_name.sql`, run in order, and are recorded with a checksum in `dbo.schema_migrations`. Editing an applied migration makes the runner stop with an error: add a new numbered file instead.

`004_readonly_user.sql` creates the login-less user `opspilot_ro` that the MCP analytics server runs queries as. Without it the analytics chat fails closed. A new table the analytics chat should read needs its own `GRANT SELECT ... TO opspilot_ro` in a new migration.

## Rules
- Use the `lpc:` prefix for any direct `sqlcmd` call. Without it the installed sqlcmd times out waiting on a named pipe. `migrate.py` uses ODBC and does not need it.
- Never change an existing table by dropping and recreating it, because that destroys data. Write an `ALTER TABLE` guarded by a column-exists check, in a new migration.
- Do not run `--seed` against a database holding real data without asking the user.
