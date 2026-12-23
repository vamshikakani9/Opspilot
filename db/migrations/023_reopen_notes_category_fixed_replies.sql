USE opspilot;
GO
-- Every "No, I still need help" note is kept in order (tickets.reopen_note stays as the latest one). The category the customer chose on the
-- Lumo form is its own column (a hint for triage, never part of the message). replies.fixed marks a reply written in code, not by the AI.
IF OBJECT_ID('dbo.ticket_notes', 'U') IS NULL
    CREATE TABLE dbo.ticket_notes (
        id         INT IDENTITY(1,1) PRIMARY KEY,
        ticket_id  INT NOT NULL REFERENCES dbo.tickets(id) ON DELETE CASCADE,
        note       NVARCHAR(500) NOT NULL,
        created_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
    );
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_ticket_notes_ticket' AND object_id = OBJECT_ID('dbo.ticket_notes'))
    CREATE INDEX ix_ticket_notes_ticket ON dbo.ticket_notes (ticket_id, id);
GO
INSERT dbo.ticket_notes (ticket_id, note, created_at)
SELECT t.id, t.reopen_note, ISNULL(t.reopened_at, SYSUTCDATETIME()) FROM dbo.tickets t
WHERE t.reopen_note IS NOT NULL AND NOT EXISTS (SELECT 1 FROM dbo.ticket_notes n WHERE n.ticket_id = t.id);
GO
IF COL_LENGTH('dbo.tickets', 'category_hint') IS NULL ALTER TABLE dbo.tickets ADD category_hint NVARCHAR(40) NULL;
GO
IF COL_LENGTH('dbo.replies', 'fixed') IS NULL ALTER TABLE dbo.replies ADD fixed BIT NOT NULL CONSTRAINT df_replies_fixed DEFAULT 0;
GO
