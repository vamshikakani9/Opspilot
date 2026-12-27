USE opspilot;
GO
-- Phase A2, action 1 (warranty lookup): the AI may now read a ticket's action as warranty_lookup. This only widens the
-- list of values the check constraint on tickets.action_intent accepts; no column, table or row changes, and code on main
-- (which never writes the new value) keeps working on the same database. Safe to run twice.
IF NOT EXISTS (SELECT 1 FROM sys.check_constraints WHERE name = 'CK_tickets_action_intent' AND definition LIKE '%warranty_lookup%')
BEGIN
    IF EXISTS (SELECT 1 FROM sys.check_constraints WHERE name = 'CK_tickets_action_intent')
        ALTER TABLE dbo.tickets DROP CONSTRAINT CK_tickets_action_intent;
    ALTER TABLE dbo.tickets ADD CONSTRAINT CK_tickets_action_intent CHECK (action_intent IN
        ('order_status', 'password_reset', 'plan_change', 'address_change', 'invoice_resend', 'warranty_lookup', 'none'));
END
GO
