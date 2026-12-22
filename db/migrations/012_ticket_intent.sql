USE opspilot;
GO
-- BR-24: what the AI read from a ticket about whether it is only a question (intent), how sure it was, whether it is in
-- English and whether the text tried to instruct it. All NULL for tickets analysed before this migration (treated as needs_action).
IF COL_LENGTH('dbo.tickets', 'intent') IS NULL
    ALTER TABLE dbo.tickets ADD intent NVARCHAR(20) NULL
        CONSTRAINT CK_tickets_intent CHECK (intent IN ('informational', 'needs_action'));
GO
IF COL_LENGTH('dbo.tickets', 'intent_confidence') IS NULL
    ALTER TABLE dbo.tickets ADD intent_confidence FLOAT NULL
        CONSTRAINT CK_tickets_intent_confidence CHECK (intent_confidence BETWEEN 0 AND 1);
GO
IF COL_LENGTH('dbo.tickets', 'is_english') IS NULL
    ALTER TABLE dbo.tickets ADD is_english BIT NULL;
GO
IF COL_LENGTH('dbo.tickets', 'injection_suspected') IS NULL
    ALTER TABLE dbo.tickets ADD injection_suspected BIT NULL;
GO
