USE opspilot;
GO
-- BR-27 (Phase A1): the mock Lumo business data behind the action tools, and the two tables the later steps use
-- (password reset tokens, actions waiting for the customer's click). Additive only: new tables, nothing changed in old ones.
-- A customer is a users row with role 'customer'; deleting that user deletes their rows here. None of these tables is
-- granted to opspilot_ro (the analytics user); see .claude/rules/mcp-and-readonly-sql.md.
IF NOT EXISTS (SELECT 1 FROM sys.sequences WHERE name = 'lumo_order_seq')
    CREATE SEQUENCE dbo.lumo_order_seq AS INT START WITH 20800 INCREMENT BY 1;
GO
IF NOT EXISTS (SELECT 1 FROM sys.sequences WHERE name = 'lumo_invoice_seq')
    CREATE SEQUENCE dbo.lumo_invoice_seq AS INT START WITH 30100 INCREMENT BY 1;
GO
IF OBJECT_ID('dbo.orders') IS NULL
CREATE TABLE dbo.orders (
    id INT IDENTITY PRIMARY KEY,
    order_number NVARCHAR(12) NOT NULL UNIQUE
        CONSTRAINT DF_orders_number DEFAULT ('LUMO-' + CAST(NEXT VALUE FOR dbo.lumo_order_seq AS NVARCHAR(10))),
    customer_id INT NOT NULL REFERENCES dbo.users(id) ON DELETE CASCADE,
    items NVARCHAR(400) NOT NULL,
    total DECIMAL(10, 2) NOT NULL,
    status NVARCHAR(20) NOT NULL CONSTRAINT CK_orders_status CHECK (status IN
        ('placed', 'packed', 'shipped', 'out_for_delivery', 'delivered', 'delayed', 'lost', 'returned')),
    carrier NVARCHAR(40) NULL,
    tracking_number NVARCHAR(60) NULL,
    shipping_address NVARCHAR(400) NULL,      -- never sent to the AI and never returned by the API
    shipped_at DATETIME2 NULL,
    estimated_delivery DATE NULL,
    delivered_at DATETIME2 NULL,
    created_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
);
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_orders_customer' AND object_id = OBJECT_ID('dbo.orders'))
    CREATE INDEX ix_orders_customer ON dbo.orders (customer_id, created_at);
GO
IF OBJECT_ID('dbo.subscriptions') IS NULL
CREATE TABLE dbo.subscriptions (
    id INT IDENTITY PRIMARY KEY,
    customer_id INT NOT NULL REFERENCES dbo.users(id) ON DELETE CASCADE,
    plan_code NVARCHAR(20) NOT NULL CONSTRAINT CK_subscriptions_plan CHECK (plan_code IN ('ai_pro_monthly', 'ai_pro_yearly')),
    status NVARCHAR(12) NOT NULL CONSTRAINT CK_subscriptions_status CHECK (status IN ('active', 'paused', 'cancelling', 'cancelled')),
    renews_at DATE NULL,
    paused_until DATE NULL,
    created_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
);
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_subscriptions_customer' AND object_id = OBJECT_ID('dbo.subscriptions'))
    CREATE INDEX ix_subscriptions_customer ON dbo.subscriptions (customer_id);
GO
IF OBJECT_ID('dbo.invoices') IS NULL
CREATE TABLE dbo.invoices (
    id INT IDENTITY PRIMARY KEY,
    invoice_number NVARCHAR(12) NOT NULL UNIQUE
        CONSTRAINT DF_invoices_number DEFAULT ('INV-' + CAST(NEXT VALUE FOR dbo.lumo_invoice_seq AS NVARCHAR(10))),
    customer_id INT NOT NULL REFERENCES dbo.users(id) ON DELETE CASCADE,
    order_number NVARCHAR(12) NULL,           -- the order it is for, or NULL for a subscription invoice
    subscription_id INT NULL REFERENCES dbo.subscriptions(id),
    description NVARCHAR(200) NOT NULL,
    amount DECIMAL(10, 2) NOT NULL,
    issued_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
);
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_invoices_customer' AND object_id = OBJECT_ID('dbo.invoices'))
    CREATE INDEX ix_invoices_customer ON dbo.invoices (customer_id, issued_at);
GO
-- Single-use password reset tokens; only the SHA-256 of a token is stored, never the token (used by step A2).
IF OBJECT_ID('dbo.password_resets') IS NULL
CREATE TABLE dbo.password_resets (
    id INT IDENTITY PRIMARY KEY,
    user_id INT NOT NULL REFERENCES dbo.users(id) ON DELETE CASCADE,
    token_hash CHAR(64) NOT NULL UNIQUE,
    expires_at DATETIME2 NOT NULL,
    used_at DATETIME2 NULL,
    created_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
);
GO
-- An action the AI proposed on a ticket that only the customer's click can perform (used by steps A3 and A4).
-- params never holds an address: the address is typed into the Lumo form and written straight to the order.
IF OBJECT_ID('dbo.pending_actions') IS NULL
CREATE TABLE dbo.pending_actions (
    id INT IDENTITY PRIMARY KEY,
    ticket_id INT NOT NULL REFERENCES dbo.tickets(id) ON DELETE CASCADE,
    customer_id INT NOT NULL REFERENCES dbo.users(id),
    kind NVARCHAR(20) NOT NULL CONSTRAINT CK_pending_actions_kind CHECK (kind IN ('pause_plan', 'cancel_plan', 'change_address')),
    params NVARCHAR(400) NULL,
    status NVARCHAR(12) NOT NULL CONSTRAINT CK_pending_actions_status CHECK (status IN
        ('proposed', 'confirmed', 'declined', 'expired', 'undone')),
    proposed_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
    decided_at DATETIME2 NULL,
    undo_until DATETIME2 NULL
);
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_pending_actions_ticket' AND object_id = OBJECT_ID('dbo.pending_actions'))
    CREATE INDEX ix_pending_actions_ticket ON dbo.pending_actions (ticket_id, status);
GO
