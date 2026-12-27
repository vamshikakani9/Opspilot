USE opspilot;
GO
-- Screenshots and PDFs attached to a ticket. The file bytes stay in the database; Claude only reads a file whose
-- allow_ai flag was ticked (images as they are, PDFs as masked text). Not granted to opspilot_ro.
IF OBJECT_ID('dbo.ticket_attachments') IS NULL
CREATE TABLE dbo.ticket_attachments (
    id INT IDENTITY PRIMARY KEY,
    ticket_id INT NOT NULL REFERENCES dbo.tickets(id) ON DELETE CASCADE,
    filename NVARCHAR(200) NOT NULL,
    kind NVARCHAR(10) NOT NULL,                   -- image | pdf
    media_type NVARCHAR(50) NOT NULL,             -- sniffed from the file's bytes, never taken from the upload
    size_bytes INT NOT NULL,
    data VARBINARY(MAX) NOT NULL,
    text_content NVARCHAR(MAX) NULL,              -- the PDF's text layer (empty text means a scan)
    allow_ai BIT NOT NULL DEFAULT 0,
    added_by NVARCHAR(100) NOT NULL,
    created_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
);
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_ticket_attachments_ticket' AND object_id = OBJECT_ID('dbo.ticket_attachments'))
    CREATE INDEX ix_ticket_attachments_ticket ON dbo.ticket_attachments (ticket_id, id);
GO
