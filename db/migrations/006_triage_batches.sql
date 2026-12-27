USE opspilot;
GO
IF OBJECT_ID('dbo.triage_batches') IS NULL
CREATE TABLE dbo.triage_batches (
    id INT IDENTITY PRIMARY KEY,
    anthropic_batch_id NVARCHAR(100) NOT NULL,     -- the Message Batches API id; results stay available there for 29 days
    prompt_version NVARCHAR(20) NULL,
    status NVARCHAR(20) NOT NULL DEFAULT 'processing',   -- processing | ended
    total INT NOT NULL DEFAULT 0,
    processed INT NOT NULL DEFAULT 0,              -- requests Claude has finished so far
    done INT NOT NULL DEFAULT 0,
    failed INT NOT NULL DEFAULT 0,
    skipped INT NOT NULL DEFAULT 0,
    stopped_reason NVARCHAR(400) NULL,
    errors NVARCHAR(MAX) NULL,                     -- JSON list of {ticket_id, reason}
    started_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
    finished_at DATETIME2 NULL
);
GO
