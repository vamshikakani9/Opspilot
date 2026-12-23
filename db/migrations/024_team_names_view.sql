USE opspilot;
GO
-- Lets the read-only analytics user (opspilot_ro) show team member names instead of "Member 1".
-- The view has only the id, display name and role of ops users: no email, password hash, token or customer.
-- opspilot_ro still has no permission on dbo.users itself; the view reads it through ownership chaining.
CREATE OR ALTER VIEW dbo.team_members AS
    SELECT id AS user_id, display_name, role
    FROM dbo.users
    WHERE role IN ('ops_specialist', 'ops_lead');
GO
GRANT SELECT ON dbo.team_members TO opspilot_ro;
GO
