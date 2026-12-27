USE opspilot;
GO
-- BR-27 step A3: a plan change the customer starts from the Account page has no ticket, so a pending action may have none.
-- Only the new BR-27 code uses this table, and the foreign key to tickets stays for the actions that do have one.
IF EXISTS (SELECT 1 FROM sys.columns WHERE object_id = OBJECT_ID('dbo.pending_actions') AND name = 'ticket_id' AND is_nullable = 0)
    ALTER TABLE dbo.pending_actions ALTER COLUMN ticket_id INT NULL;
GO
-- The Account page looks up a customer's latest actions, and the daily limit counts them.
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_pending_actions_customer' AND object_id = OBJECT_ID('dbo.pending_actions'))
    CREATE INDEX ix_pending_actions_customer ON dbo.pending_actions (customer_id, proposed_at);
GO
