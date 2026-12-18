USE opspilot;
GO
-- One-sentence AI summary of each ticket (written by triage).
IF COL_LENGTH('dbo.tickets', 'summary') IS NULL
    ALTER TABLE dbo.tickets ADD summary NVARCHAR(500) NULL;
GO
-- Tie audit rows to a ticket so the ticket page can show what the agent did, plus a short result note.
IF COL_LENGTH('dbo.audit_log', 'ticket_id') IS NULL
    ALTER TABLE dbo.audit_log ADD ticket_id INT NULL, outcome NVARCHAR(400) NULL;
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_audit_log_ticket' AND object_id = OBJECT_ID('dbo.audit_log'))
    CREATE INDEX ix_audit_log_ticket ON dbo.audit_log (ticket_id, id);
GO
