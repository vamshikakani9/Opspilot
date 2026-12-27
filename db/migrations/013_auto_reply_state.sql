USE opspilot;
GO
-- BR-24 step 2: the lead's on/off switch for AI auto-reply, and what was decided for each ticket. Nothing is sent from
-- these columns; they only record the checks and (when every check passed) the reply the AI wrote. Switch is OFF by default.
IF OBJECT_ID('dbo.app_settings') IS NULL
    CREATE TABLE dbo.app_settings (
        setting_key NVARCHAR(60) NOT NULL PRIMARY KEY,
        setting_value NVARCHAR(200) NOT NULL,
        updated_by NVARCHAR(100) NULL,
        updated_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
    );
GO
IF NOT EXISTS (SELECT 1 FROM dbo.app_settings WHERE setting_key = 'auto_reply_enabled')
    INSERT dbo.app_settings (setting_key, setting_value) VALUES ('auto_reply_enabled', '0');
GO
-- NULL = never considered. checking = a decision is in progress. The later states are used by the hold and send step.
IF COL_LENGTH('dbo.tickets', 'auto_reply_state') IS NULL
    ALTER TABLE dbo.tickets ADD auto_reply_state NVARCHAR(20) NULL
        CONSTRAINT CK_tickets_auto_reply_state CHECK (auto_reply_state IN
            ('checking', 'blocked', 'eligible', 'held', 'sent', 'cancelled', 'edited', 'reopened'));
GO
IF COL_LENGTH('dbo.tickets', 'auto_reply_reason') IS NULL ALTER TABLE dbo.tickets ADD auto_reply_reason NVARCHAR(400) NULL;
GO
IF COL_LENGTH('dbo.tickets', 'auto_reply_checks') IS NULL ALTER TABLE dbo.tickets ADD auto_reply_checks NVARCHAR(MAX) NULL;
GO
IF COL_LENGTH('dbo.tickets', 'auto_reply_text') IS NULL ALTER TABLE dbo.tickets ADD auto_reply_text NVARCHAR(MAX) NULL;
GO
IF COL_LENGTH('dbo.tickets', 'auto_reply_sources') IS NULL ALTER TABLE dbo.tickets ADD auto_reply_sources NVARCHAR(MAX) NULL;
GO
IF COL_LENGTH('dbo.tickets', 'auto_reply_confidence') IS NULL ALTER TABLE dbo.tickets ADD auto_reply_confidence FLOAT NULL;
GO
IF COL_LENGTH('dbo.tickets', 'auto_reply_model') IS NULL ALTER TABLE dbo.tickets ADD auto_reply_model NVARCHAR(80) NULL;
GO
IF COL_LENGTH('dbo.tickets', 'auto_reply_prompt') IS NULL ALTER TABLE dbo.tickets ADD auto_reply_prompt NVARCHAR(120) NULL;
GO
-- When the state was last set: the start of a decision while checking, the decision time afterwards (the per-customer day count uses it).
IF COL_LENGTH('dbo.tickets', 'auto_reply_at') IS NULL ALTER TABLE dbo.tickets ADD auto_reply_at DATETIME2 NULL;
GO
