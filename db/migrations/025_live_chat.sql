USE opspilot;
GO
-- Live chat on the Lumo website: one session per conversation and its messages. Additive only: two new tables,
-- no existing table is changed (a chat that is handed to a person links to its ticket from here, not the other way).
-- Neither table is granted to opspilot_ro (the analytics user): chats are private. The customer API never returns
-- outcome, held_draft or sources; they are for the team only. Deleting a customer deletes their chats.
IF OBJECT_ID('dbo.chat_sessions') IS NULL
CREATE TABLE dbo.chat_sessions (
    id INT IDENTITY PRIMARY KEY,
    customer_user_id INT NOT NULL REFERENCES dbo.users(id) ON DELETE CASCADE,
    status NVARCHAR(12) NOT NULL CONSTRAINT DF_chat_sessions_status DEFAULT 'open'
        CONSTRAINT CK_chat_sessions_status CHECK (status IN ('open', 'answered', 'handed_off', 'closed')),
    ticket_id INT NULL REFERENCES dbo.tickets(id),     -- set only when the customer chose "Talk to our team"
    created_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
    last_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
);
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_chat_sessions_customer' AND object_id = OBJECT_ID('dbo.chat_sessions'))
    CREATE INDEX ix_chat_sessions_customer ON dbo.chat_sessions (customer_user_id, last_at);
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_chat_sessions_ticket' AND object_id = OBJECT_ID('dbo.chat_sessions'))
    CREATE INDEX ix_chat_sessions_ticket ON dbo.chat_sessions (ticket_id) WHERE ticket_id IS NOT NULL;
GO
IF OBJECT_ID('dbo.chat_messages') IS NULL
CREATE TABLE dbo.chat_messages (
    id INT IDENTITY PRIMARY KEY,
    session_id INT NOT NULL REFERENCES dbo.chat_sessions(id) ON DELETE CASCADE,
    role NVARCHAR(10) NOT NULL CONSTRAINT CK_chat_messages_role CHECK (role IN ('customer', 'ai', 'system')),
    body NVARCHAR(4000) NOT NULL,
    created_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
    outcome NVARCHAR(400) NULL,        -- staff only: why the AI answered or handed over (plain words)
    held_draft NVARCHAR(MAX) NULL,     -- staff only: a reply the reviewer held, kept for the person who answers
    sources NVARCHAR(MAX) NULL         -- staff only: JSON list of the documents the answer came from
);
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_chat_messages_session' AND object_id = OBJECT_ID('dbo.chat_messages'))
    CREATE INDEX ix_chat_messages_session ON dbo.chat_messages (session_id, id);
GO
