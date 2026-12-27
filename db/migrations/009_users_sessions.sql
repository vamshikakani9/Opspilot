USE opspilot;
GO
-- Sign-in (BR-19). One table for every person: ops specialists, the ops lead and customers.
-- Passwords are bcrypt hashes. Not granted to opspilot_ro, so the analytics user cannot read any of these tables.
IF OBJECT_ID('dbo.users') IS NULL
CREATE TABLE dbo.users (
    id INT IDENTITY PRIMARY KEY,
    username NVARCHAR(64) NOT NULL,               -- stored lower-case
    display_name NVARCHAR(100) NOT NULL,
    password_hash NVARCHAR(100) NOT NULL,
    role NVARCHAR(20) NOT NULL CHECK (role IN ('ops_specialist', 'ops_lead', 'customer')),
    email NVARCHAR(200) NULL,
    is_active BIT NOT NULL DEFAULT 1,
    created_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
);
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ux_users_username' AND object_id = OBJECT_ID('dbo.users'))
    CREATE UNIQUE INDEX ux_users_username ON dbo.users (username);
GO
-- Only a SHA-256 of the cookie token is stored, so a copy of the database cannot be used to sign in.
IF OBJECT_ID('dbo.sessions') IS NULL
CREATE TABLE dbo.sessions (
    id INT IDENTITY PRIMARY KEY,
    token_hash CHAR(64) NOT NULL,
    user_id INT NOT NULL REFERENCES dbo.users(id) ON DELETE CASCADE,
    remember BIT NOT NULL DEFAULT 0,
    created_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
    last_seen_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
    expires_at DATETIME2 NOT NULL
);
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ux_sessions_token' AND object_id = OBJECT_ID('dbo.sessions'))
    CREATE UNIQUE INDEX ux_sessions_token ON dbo.sessions (token_hash);
GO
-- Every sign-in try, counted by the typed username (lower-cased, cut to 64), so unknown names lock the same way.
IF OBJECT_ID('dbo.login_attempts') IS NULL
CREATE TABLE dbo.login_attempts (
    id INT IDENTITY PRIMARY KEY,
    username NVARCHAR(64) NOT NULL,
    succeeded BIT NOT NULL,
    created_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
);
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_login_attempts_user' AND object_id = OBJECT_ID('dbo.login_attempts'))
    CREATE INDEX ix_login_attempts_user ON dbo.login_attempts (username, created_at);
GO
