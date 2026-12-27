USE opspilot;
GO
IF OBJECT_ID('dbo.outbox') IS NULL
CREATE TABLE dbo.outbox (
    id INT IDENTITY PRIMARY KEY,
    reply_id INT NOT NULL UNIQUE REFERENCES dbo.replies(id),
    ticket_id INT NOT NULL REFERENCES dbo.tickets(id),
    to_email NVARCHAR(200) NOT NULL,
    subject NVARCHAR(300) NOT NULL,
    body NVARCHAR(MAX) NOT NULL,
    transport NVARCHAR(20) NOT NULL,          -- mock | smtp
    status NVARCHAR(20) NOT NULL,             -- delivered | failed
    error NVARCHAR(500) NULL,
    created_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
);
GO
