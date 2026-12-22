USE opspilot;
GO
-- BR-27 step A2: the outbox also records notices to customers that are not replies (the password reset email).
-- Additive only: existing code keeps inserting reply rows, which get kind 'reply' from the default.
IF COL_LENGTH('dbo.outbox', 'kind') IS NULL
    ALTER TABLE dbo.outbox ADD kind NVARCHAR(20) NOT NULL CONSTRAINT DF_outbox_kind DEFAULT 'reply';
GO
-- A UNIQUE constraint allows only one NULL, so it is replaced by a filtered unique index with the same guarantee
-- for replies: one outbox row per reply, never two deliveries.
DECLARE @uq sysname = (
    SELECT kc.name FROM sys.key_constraints kc
    JOIN sys.index_columns ic ON ic.object_id = kc.parent_object_id AND ic.index_id = kc.unique_index_id
    JOIN sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id
    WHERE kc.parent_object_id = OBJECT_ID('dbo.outbox') AND kc.type = 'UQ' AND c.name = 'reply_id');
IF @uq IS NOT NULL EXEC('ALTER TABLE dbo.outbox DROP CONSTRAINT ' + @uq);
GO
ALTER TABLE dbo.outbox ALTER COLUMN reply_id INT NULL;
GO
ALTER TABLE dbo.outbox ALTER COLUMN ticket_id INT NULL;
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'UX_outbox_reply_id' AND object_id = OBJECT_ID('dbo.outbox'))
    CREATE UNIQUE INDEX UX_outbox_reply_id ON dbo.outbox (reply_id) WHERE reply_id IS NOT NULL;
GO
