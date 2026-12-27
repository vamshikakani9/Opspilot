USE opspilot;
GO
-- Read-only identity for the MCP analytics server. It has no login: the server connects normally and
-- runs each query under EXECUTE AS USER = 'opspilot_ro', so SQL Server itself (not our regex) enforces
-- read-only access. It can read only the three analytics tables: not audit_log, api_usage or outbox.
IF USER_ID('opspilot_ro') IS NULL
    CREATE USER opspilot_ro WITHOUT LOGIN;
GO
GRANT SELECT ON dbo.tickets   TO opspilot_ro;
GRANT SELECT ON dbo.replies   TO opspilot_ro;
GRANT SELECT ON dbo.documents TO opspilot_ro;
GO
