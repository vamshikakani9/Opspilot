---
paths:
  - "db/**"
  - "backend/app/db.py"
---

# Database

- Apply with `python db\migrate.py [--seed] [--status]` (skill `setup-database`). Connection: Windows auth to `.\SQLEXPRESS`, database `opspilot`, override with `DB_CONN`.
- Migrations: `db/migrations/NNN_name.sql`, run in order, checksummed in `dbo.schema_migrations`. Never edit an applied one (the runner errors); add the next number.
- Never drop and recreate a table (destroys data): use `ALTER TABLE` guarded by an existence check, in a new migration.
- Scripts must be re-runnable; `db/seed.sql` is idempotent per row. Don't run `--seed` on a database with real data without asking.
- T-SQL: `TOP`, not `LIMIT`; batches split by `GO`. A new table the analytics user may read needs `GRANT SELECT ... TO opspilot_ro` in a migration (see `mcp-and-readonly-sql.md`).
- Databases: `opspilot` (dev) and `opspilot_test` (all tests; built by `migrate.py --test-db` and by `conftest.py`). `migrate.py` rewrites `USE opspilot` in memory for any other name; never hard-code the name in new SQL beyond that first `USE opspilot;` line.
- Direct `sqlcmd`: `-S "lpc:.\SQLEXPRESS" -E -C` (the plain name times out); `migrate.py` and the app use ODBC and are unaffected.
- `backend/app/db.py` (`query`, `execute` returning `SCOPE_IDENTITY`, `audit`): every state-changing action writes to `audit_log` through `db.audit`; use `?` placeholders, never string-format user input into SQL.
- Tables: `tickets`, `replies`, `documents`, `audit_log`, `api_usage`, `outbox`, `triage_batches`, `eval_results`, `ticket_attachments`, `users`, `sessions`, `login_attempts` (migration 009, never granted to `opspilot_ro`); `orders.previous_shipping_address` (021) holds the old address only for the 24-hour undo and, like `shipping_address`, is never selected by a read function, `outbox` (migration 019 adds `kind`, nullable `reply_id` and `ticket_id` for notices; one row per reply is kept by a filtered unique index), `password_resets`, `orders`, `subscriptions`, `invoices`, `pending_actions` (017; migration 020 makes `ticket_id` nullable for Account-page changes; 022 widens the `kind` CHECK to include `resend_invoice`; never granted to `opspilot_ro`), `app_settings` (migration 013, also the per-action switches `action_<name>_enabled` from BR-27, on in development and off elsewhere when no row exists; the auto-reply switch off by default and, from migration 015, the auto-draft switch on by default; not granted to `opspilot_ro`), `orders`, `subscriptions`, `invoices`, `password_resets`, `pending_actions` (migration 017, BR-27; mock Lumo data, never granted to `opspilot_ro`; `orders.shipping_address` is never returned by an API or sent to the AI; column `plan_code` because `plan` is reserved in T-SQL), `schema_migrations`.
- `python db\migrate.py --seed` also creates the 10 DEMO ONLY users (`db/seed_demo_users.py`) and refuses unless `ENV=development`.
