USE opspilot;
GO
-- BR-32: a sent reply no longer resolves the ticket; it waits for the customer ('waiting_customer'; tickets.status has no CHECK, so
-- no constraint changes). waiting_since is when it entered that status (the auto-close timer reads it). resolved_by says who
-- resolved it: customer, auto_close or person (NULL for tickets resolved before this migration). The reopen note is what the customer
-- wrote when they said they still need help; reopened_at is when.
IF COL_LENGTH('dbo.tickets', 'waiting_since') IS NULL ALTER TABLE dbo.tickets ADD waiting_since DATETIME2 NULL;
GO
IF COL_LENGTH('dbo.tickets', 'resolved_by') IS NULL ALTER TABLE dbo.tickets ADD resolved_by NVARCHAR(12) NULL;
GO
IF COL_LENGTH('dbo.tickets', 'reopen_note') IS NULL ALTER TABLE dbo.tickets ADD reopen_note NVARCHAR(500) NULL;
GO
IF COL_LENGTH('dbo.tickets', 'reopened_at') IS NULL ALTER TABLE dbo.tickets ADD reopened_at DATETIME2 NULL;
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_tickets_waiting' AND object_id = OBJECT_ID('dbo.tickets'))
    CREATE INDEX ix_tickets_waiting ON dbo.tickets (waiting_since) WHERE status = 'waiting_customer';
GO
