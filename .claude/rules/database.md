---
paths:
  - "db/**"
  - "backend/app/db.py"
---

# Database

- Apply with `python db\migrate.py [--seed] [--status]` (see the `setup-database` skill).
- Migrations are `db/migrations/NNN_name.sql`, run in order, and recorded with a checksum in `dbo.schema_migrations`. Never edit an applied migration (the runner stops with an error); add the next numbered file.
- Never change a table by dropping and recreating it: that destroys data. Use `ALTER TABLE` guarded by an existence check, in a new migration.
- Scripts must be safe to re-run. Seed data (`db/seed.sql`) is idempotent per row. Do not run `--seed` against a database holding real data without asking.
- T-SQL: `TOP`, not `LIMIT`. Batches are separated by `GO` lines.
- For direct `sqlcmd` use the `lpc:` prefix (`-S "lpc:.\SQLEXPRESS" -E -C`); plain `.\SQLEXPRESS` times out. `migrate.py` and the app use ODBC and are unaffected.
- All state-changing actions write to `audit_log` through `db.audit`. Use parameter placeholders (`?`); never build SQL with string formatting from user input.
- Connection is Windows auth to `.\SQLEXPRESS`, database `opspilot`, overridable with `DB_CONN`.
