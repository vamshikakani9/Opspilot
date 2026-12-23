USE opspilot;
GO
-- BR-27 step A5: pending_actions.kind may also be 'resend_invoice'. The CHECK is widened (never narrowed), so existing rows stay valid
-- and the code on main, which never writes that kind, keeps working. Guarded: runs only while the constraint does not yet allow it.
IF EXISTS (SELECT 1 FROM sys.check_constraints WHERE name = 'CK_pending_actions_kind' AND definition NOT LIKE '%resend_invoice%')
BEGIN
    ALTER TABLE dbo.pending_actions DROP CONSTRAINT CK_pending_actions_kind;
    ALTER TABLE dbo.pending_actions ADD CONSTRAINT CK_pending_actions_kind
        CHECK (kind IN ('pause_plan', 'cancel_plan', 'change_address', 'resend_invoice'));
END
GO
