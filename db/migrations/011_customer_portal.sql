USE opspilot;
GO
-- Customer portal (BR-22). A ticket can belong to a customer account; the portal shows a customer only their own tickets.
IF COL_LENGTH('dbo.tickets', 'customer_user_id') IS NULL
    ALTER TABLE dbo.tickets ADD customer_user_id INT NULL REFERENCES dbo.users(id);
GO
-- Who created the ticket: the customer in the portal, or an ops user. The 10-a-day portal limit counts only 'portal'.
IF COL_LENGTH('dbo.tickets', 'created_via') IS NULL
    ALTER TABLE dbo.tickets ADD created_via NVARCHAR(10) NOT NULL
        CONSTRAINT DF_tickets_created_via DEFAULT 'ops' CONSTRAINT CK_tickets_created_via CHECK (created_via IN ('portal', 'ops'));
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_tickets_customer_created' AND object_id = OBJECT_ID('dbo.tickets'))
    CREATE INDEX IX_tickets_customer_created ON dbo.tickets (customer_user_id, created_at);
GO
-- One customer account per email, so linking a ticket by its email can never be ambiguous.
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ux_users_customer_email' AND object_id = OBJECT_ID('dbo.users'))
    CREATE UNIQUE INDEX ux_users_customer_email ON dbo.users (email) WHERE role = 'customer' AND email IS NOT NULL;
GO
-- Link the tickets that already exist to the customer account with the same email (case-insensitive); safe to re-run.
UPDATE t SET customer_user_id = u.id
FROM dbo.tickets t JOIN dbo.users u ON u.role = 'customer' AND u.email = t.customer_email
WHERE t.customer_user_id IS NULL;
GO
