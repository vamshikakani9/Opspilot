USE opspilot;
GO
-- BR-27 step A4: the address an order had before the customer changed it, kept only so the customer can undo within 24 hours.
-- Like shipping_address it is never selected by any read function and never reaches the API, the AI, the audit log or an email.
IF COL_LENGTH('dbo.orders', 'previous_shipping_address') IS NULL
    ALTER TABLE dbo.orders ADD previous_shipping_address NVARCHAR(400) NULL;
GO
