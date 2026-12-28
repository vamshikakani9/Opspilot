USE opspilot;
GO
-- AI Health page. Additive only: three nullable columns and three indexes; nothing is changed or removed and no existing row is touched.
-- replies.ai_original_draft is the text the AI wrote, saved once when the AI writes a draft and never overwritten, so the page can tell
-- "approved unchanged" from "edited". Rows from before this migration stay NULL and are shown as "not measured".
-- api_usage.ticket_id and chat_session_id say which ticket or chat a call was made for (NULL for calls that belong to neither, such as Ask Docs),
-- so the page can work out cost per ticket. No foreign keys: deleting a ticket or chat must never be blocked by its cost history.
-- opspilot_ro gets nothing here: it still cannot read api_usage, audit_log or replies.

IF COL_LENGTH('dbo.replies', 'ai_original_draft') IS NULL
    ALTER TABLE dbo.replies ADD ai_original_draft NVARCHAR(MAX) NULL;
GO
IF COL_LENGTH('dbo.api_usage', 'ticket_id') IS NULL
    ALTER TABLE dbo.api_usage ADD ticket_id INT NULL;
GO
IF COL_LENGTH('dbo.api_usage', 'chat_session_id') IS NULL
    ALTER TABLE dbo.api_usage ADD chat_session_id INT NULL;
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_api_usage_created' AND object_id = OBJECT_ID('dbo.api_usage'))
    CREATE INDEX ix_api_usage_created ON dbo.api_usage (created_at, feature) INCLUDE (cost_usd, latency_ms, status);
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_api_usage_ticket' AND object_id = OBJECT_ID('dbo.api_usage'))
    CREATE INDEX ix_api_usage_ticket ON dbo.api_usage (ticket_id, chat_session_id) INCLUDE (cost_usd);
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_audit_log_action_created' AND object_id = OBJECT_ID('dbo.audit_log'))
    CREATE INDEX ix_audit_log_action_created ON dbo.audit_log (action, created_at) INCLUDE (ticket_id);
GO
