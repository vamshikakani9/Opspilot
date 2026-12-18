USE opspilot;
GO
-- Results of the live quality evals (one row per run), so the Usage dashboard can show triage accuracy.
-- Not granted to opspilot_ro: the analytics user cannot read it.
IF OBJECT_ID('dbo.eval_results') IS NULL
CREATE TABLE dbo.eval_results (
    id INT IDENTITY PRIMARY KEY,
    created_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
    suite NVARCHAR(30) NOT NULL,                  -- triage
    model NVARCHAR(100) NULL,
    prompt_version NVARCHAR(20) NULL,
    cases INT NOT NULL,
    category_hits INT NOT NULL,
    priority_hits INT NOT NULL
);
GO
