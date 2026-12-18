USE opspilot;
GO
IF OBJECT_ID('dbo.api_usage') IS NULL
CREATE TABLE dbo.api_usage (
    id INT IDENTITY PRIMARY KEY,
    created_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
    feature NVARCHAR(50) NOT NULL,          -- triage | draft | analytics
    model NVARCHAR(100) NOT NULL,
    input_tokens INT NOT NULL DEFAULT 0,
    output_tokens INT NOT NULL DEFAULT 0,
    cache_read_tokens INT NOT NULL DEFAULT 0,
    cache_creation_tokens INT NOT NULL DEFAULT 0,
    total_tokens INT NOT NULL DEFAULT 0,
    cost_usd DECIMAL(12,6) NOT NULL DEFAULT 0,
    latency_ms INT NOT NULL DEFAULT 0,
    status NVARCHAR(20) NOT NULL,           -- ok | error
    error NVARCHAR(500) NULL,
    request_id NVARCHAR(100) NULL
);
GO
