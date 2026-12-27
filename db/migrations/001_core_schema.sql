IF DB_ID('opspilot') IS NULL CREATE DATABASE opspilot;
GO
USE opspilot;
GO
IF OBJECT_ID('dbo.tickets') IS NULL
CREATE TABLE dbo.tickets (
    id INT IDENTITY PRIMARY KEY,
    customer_email NVARCHAR(200) NOT NULL,
    subject NVARCHAR(300) NOT NULL,
    body NVARCHAR(MAX) NOT NULL,
    category NVARCHAR(50) NULL,
    priority NVARCHAR(20) NULL,
    sentiment NVARCHAR(20) NULL,
    status NVARCHAR(20) NOT NULL DEFAULT 'new',  -- new|triaged|drafted|resolved
    created_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
    resolved_at DATETIME2 NULL
);
GO
IF OBJECT_ID('dbo.replies') IS NULL
CREATE TABLE dbo.replies (
    id INT IDENTITY PRIMARY KEY,
    ticket_id INT NOT NULL REFERENCES dbo.tickets(id),
    draft NVARCHAR(MAX) NOT NULL,
    sources NVARCHAR(MAX) NULL,                   -- JSON list of doc ids/titles
    status NVARCHAR(20) NOT NULL DEFAULT 'pending', -- pending|approved|rejected|sent
    reviewer NVARCHAR(100) NULL,
    created_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
    decided_at DATETIME2 NULL
);
GO
IF OBJECT_ID('dbo.documents') IS NULL
BEGIN
CREATE TABLE dbo.documents (
    id INT IDENTITY PRIMARY KEY,
    title NVARCHAR(300) NOT NULL,
    content NVARCHAR(MAX) NOT NULL,
    created_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
);
END
GO
IF OBJECT_ID('dbo.audit_log') IS NULL
CREATE TABLE dbo.audit_log (
    id INT IDENTITY PRIMARY KEY,
    actor NVARCHAR(100) NOT NULL,
    action NVARCHAR(100) NOT NULL,
    detail NVARCHAR(MAX) NULL,
    created_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
);
GO
