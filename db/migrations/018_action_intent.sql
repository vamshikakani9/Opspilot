USE opspilot;
GO
-- BR-27 step A6: what the customer wants done with their Lumo account or order, as read by the AI at triage.
-- NULL = tickets analysed before this column existed. The value only ever steers the checks; it never performs anything.
IF COL_LENGTH('dbo.tickets', 'action_intent') IS NULL
    ALTER TABLE dbo.tickets ADD action_intent NVARCHAR(20) NULL
        CONSTRAINT CK_tickets_action_intent CHECK (action_intent IN
            ('order_status', 'password_reset', 'plan_change', 'address_change', 'invoice_resend', 'none'));
GO
