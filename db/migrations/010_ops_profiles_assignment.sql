USE opspilot;
GO
-- Capacity of each ops user. "active" means available for new tickets (off = on leave); users.is_active is the
-- account switch, and both must be on for someone to be assigned. Never granted to opspilot_ro.
IF OBJECT_ID('dbo.ops_profiles') IS NULL
CREATE TABLE dbo.ops_profiles (
    user_id INT NOT NULL PRIMARY KEY REFERENCES dbo.users(id) ON DELETE CASCADE,
    max_open INT NOT NULL CHECK (max_open > 0),
    active BIT NOT NULL DEFAULT 1
);
GO
-- Which categories an ops user covers: their main area(s) and the ones they also handle. Never granted to opspilot_ro.
IF OBJECT_ID('dbo.ops_expertise') IS NULL
CREATE TABLE dbo.ops_expertise (
    user_id INT NOT NULL REFERENCES dbo.users(id) ON DELETE CASCADE,
    category NVARCHAR(50) NOT NULL CHECK (category IN ('billing', 'account', 'shipping', 'technical', 'other')),
    level NVARCHAR(10) NOT NULL CHECK (level IN ('main', 'also')),
    PRIMARY KEY (user_id, category)
);
GO
-- Who owns a ticket. Needs a lead is assigned_to NULL with assignment_source 'needs_lead', not a new status.
IF COL_LENGTH('dbo.tickets', 'assigned_to') IS NULL
    ALTER TABLE dbo.tickets ADD assigned_to INT NULL REFERENCES dbo.users(id);
GO
IF COL_LENGTH('dbo.tickets', 'assignment_reason') IS NULL
    ALTER TABLE dbo.tickets ADD assignment_reason NVARCHAR(500) NULL;
GO
IF COL_LENGTH('dbo.tickets', 'assignment_source') IS NULL
    ALTER TABLE dbo.tickets ADD assignment_source NVARCHAR(20) NULL
        CONSTRAINT CK_tickets_assignment_source CHECK (assignment_source IN ('claude', 'fallback', 'manual', 'needs_lead'));
GO
IF COL_LENGTH('dbo.tickets', 'similar_ticket_id') IS NULL
    ALTER TABLE dbo.tickets ADD similar_ticket_id INT NULL REFERENCES dbo.tickets(id);
GO
IF COL_LENGTH('dbo.tickets', 'assigned_at') IS NULL
    ALTER TABLE dbo.tickets ADD assigned_at DATETIME2 NULL;
GO
-- Speeds up the open-ticket count per ops user (open = status is not resolved).
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_tickets_assigned_status' AND object_id = OBJECT_ID('dbo.tickets'))
    CREATE INDEX IX_tickets_assigned_status ON dbo.tickets (assigned_to, status);
GO
