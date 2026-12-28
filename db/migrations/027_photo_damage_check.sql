USE opspilot;
GO
-- Photo damage check. Additive only: two new tables, one view, one new column on chat_messages and one on chat_sessions.
-- Photo bytes are NOT stored here: they live on disk (UPLOAD_DIR, outside any web root); the database keeps the path, size,
-- type, checksum and uploader. Neither table is granted to opspilot_ro (the analytics user); it reads only the aggregate-safe
-- view at the end. A photo kept for a chat that never became a ticket has ticket_id NULL and stays linked to the chat only.

IF OBJECT_ID('dbo.damage_photos') IS NULL
CREATE TABLE dbo.damage_photos (
    id INT IDENTITY PRIMARY KEY,
    customer_user_id INT NOT NULL REFERENCES dbo.users(id) ON DELETE CASCADE,   -- the uploader
    session_id INT NULL,                                                         -- the live chat it came from (no foreign key: deleting chats must not be blocked)
    ticket_id INT NULL REFERENCES dbo.tickets(id) ON DELETE SET NULL,           -- set when the ticket exists
    storage_path NVARCHAR(260) NOT NULL,                                         -- file name under UPLOAD_DIR, never a full path
    media_type NVARCHAR(30) NOT NULL,
    size_bytes INT NOT NULL,
    sha256 CHAR(64) NOT NULL,
    checked_at DATETIME2 NULL,                                                   -- set when an AI call was started for it; counts toward the daily limit
    created_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
);
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_damage_photos_customer' AND object_id = OBJECT_ID('dbo.damage_photos'))
    CREATE INDEX ix_damage_photos_customer ON dbo.damage_photos (customer_user_id, checked_at);
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_damage_photos_ticket' AND object_id = OBJECT_ID('dbo.damage_photos'))
    CREATE INDEX ix_damage_photos_ticket ON dbo.damage_photos (ticket_id) WHERE ticket_id IS NOT NULL;
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_damage_photos_session' AND object_id = OBJECT_ID('dbo.damage_photos'))
    CREATE INDEX ix_damage_photos_session ON dbo.damage_photos (session_id) WHERE session_id IS NOT NULL;
GO
IF OBJECT_ID('dbo.photo_assessments') IS NULL
CREATE TABLE dbo.photo_assessments (
    id INT IDENTITY PRIMARY KEY,
    photo_id INT NOT NULL REFERENCES dbo.damage_photos(id) ON DELETE CASCADE,
    damage_type NVARCHAR(120) NOT NULL DEFAULT '',
    location NVARCHAR(120) NOT NULL DEFAULT '',
    likely_cause NVARCHAR(20) NOT NULL CONSTRAINT CK_photo_assessments_cause CHECK (likely_cause IN ('manufacturing_defect', 'accidental', 'wear', 'unclear')),
    confidence DECIMAL(3,2) NOT NULL,
    visible_evidence NVARCHAR(MAX) NOT NULL DEFAULT '[]',                       -- JSON list of short phrases
    image_quality NVARCHAR(12) NOT NULL CONSTRAINT CK_photo_assessments_quality CHECK (image_quality IN ('good', 'poor', 'not_glasses')),
    suggested_next_step NVARCHAR(400) NOT NULL DEFAULT '',
    warranty NVARCHAR(1000) NULL,                                                -- the warranty sentence from the existing lookup, or NULL when a person must check
    reply_kind NVARCHAR(20) NOT NULL DEFAULT 'none',                             -- what the customer got: assessment, retry, handoff
    reviewer NVARCHAR(MAX) NULL,                                                 -- JSON: verdict, reason, issues
    prompts NVARCHAR(200) NULL,
    status NVARCHAR(12) NOT NULL CONSTRAINT DF_photo_assessments_status DEFAULT 'ai'
        CONSTRAINT CK_photo_assessments_status CHECK (status IN ('ai', 'confirmed', 'overridden')),
    decided_by NVARCHAR(100) NULL,
    decided_at DATETIME2 NULL,
    decision_note NVARCHAR(500) NULL,
    created_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
);
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_photo_assessments_photo' AND object_id = OBJECT_ID('dbo.photo_assessments'))
    CREATE UNIQUE INDEX ix_photo_assessments_photo ON dbo.photo_assessments (photo_id);
GO
IF COL_LENGTH('dbo.chat_messages', 'photo_id') IS NULL
    ALTER TABLE dbo.chat_messages ADD photo_id INT NULL;     -- the photo a customer message carried (no foreign key, like session_id above)
GO
IF COL_LENGTH('dbo.chat_sessions', 'photo_consent') IS NULL
    ALTER TABLE dbo.chat_sessions ADD photo_consent BIT NOT NULL CONSTRAINT DF_chat_sessions_photo_consent DEFAULT 0;   -- the customer ticked "Let our AI look at this photo" once in this chat
GO
-- The Analytics "Photo checks" tile: counts and percentages only, nothing about the customer, the photo or its wording.
CREATE OR ALTER VIEW dbo.photo_check_stats_v AS
SELECT a.likely_cause, a.image_quality, a.status, a.created_at
FROM dbo.photo_assessments a;
GO
IF USER_ID('opspilot_ro') IS NOT NULL
    GRANT SELECT ON dbo.photo_check_stats_v TO opspilot_ro;
GO
