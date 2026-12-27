USE opspilot;
GO
-- BR-24 part 2b: the AI drafts a reply (pending, for a person to approve) for tickets that need a human. The state column is the
-- atomic claim that stops a ticket being drafted twice. NULL = never considered. The lead's switch is ON by default.
IF COL_LENGTH('dbo.tickets', 'auto_draft_state') IS NULL
    ALTER TABLE dbo.tickets ADD auto_draft_state NVARCHAR(12) NULL
        CONSTRAINT CK_tickets_auto_draft_state CHECK (auto_draft_state IN ('drafting', 'drafted', 'skipped', 'failed'));
GO
IF COL_LENGTH('dbo.tickets', 'auto_draft_reason') IS NULL ALTER TABLE dbo.tickets ADD auto_draft_reason NVARCHAR(400) NULL;
GO
IF COL_LENGTH('dbo.tickets', 'auto_draft_reply_id') IS NULL ALTER TABLE dbo.tickets ADD auto_draft_reply_id INT NULL;
GO
IF COL_LENGTH('dbo.tickets', 'auto_draft_at') IS NULL ALTER TABLE dbo.tickets ADD auto_draft_at DATETIME2 NULL;
GO
IF NOT EXISTS (SELECT 1 FROM dbo.app_settings WHERE setting_key = 'auto_draft_enabled')
    INSERT dbo.app_settings (setting_key, setting_value) VALUES ('auto_draft_enabled', '1');
GO
