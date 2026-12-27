USE opspilot;
GO
-- BR-24 step 3: an AI auto-reply waits in the replies table (status 'held') until send_after, then a fixed job sends it.
-- source: 'ai' = written by the AI and held, 'ai_edited' = held reply a person edited (now an ordinary draft), NULL = every other reply.
IF COL_LENGTH('dbo.replies', 'source') IS NULL ALTER TABLE dbo.replies ADD source NVARCHAR(12) NULL;
GO
IF COL_LENGTH('dbo.replies', 'send_after') IS NULL ALTER TABLE dbo.replies ADD send_after DATETIME2 NULL;
GO
-- The sender looks only at held rows that are due.
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_replies_held_due' AND object_id = OBJECT_ID('dbo.replies'))
    CREATE INDEX ix_replies_held_due ON dbo.replies (send_after) WHERE status = 'held';
GO
-- A ticket can have at most one AI reply waiting or being sent, whatever the code does.
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ux_replies_one_ai_in_flight' AND object_id = OBJECT_ID('dbo.replies'))
    CREATE UNIQUE INDEX ux_replies_one_ai_in_flight ON dbo.replies (ticket_id) WHERE source = 'ai' AND status IN ('held', 'sending');
GO
