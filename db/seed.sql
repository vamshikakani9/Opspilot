USE opspilot;
GO
-- Demo data. Idempotent: each row is inserted only if its title / (email, subject) is not already there,
-- so it can be re-run and extended without duplicating or disturbing existing rows.

;WITH d(title, content) AS (
    SELECT * FROM (VALUES
    ('Refund Policy', 'Customers may request a full refund within 30 days of purchase. After 30 days, refunds are issued as account credit. Refunds take 5-7 business days to appear.'),
    ('Password Reset', 'To reset a password go to Settings > Security > Reset password. A reset link is emailed and expires after 1 hour. If no email arrives, check spam, then contact support.'),
    ('Shipping Times', 'Standard shipping takes 3-5 business days. Express takes 1-2 business days. International orders take 7-14 days and may incur customs fees.'),
    ('Plan Upgrades', 'You can upgrade your plan anytime from Billing. The change is prorated and takes effect immediately. Downgrades apply at the next billing cycle.'),
    ('Two-Factor Authentication', 'Enable two-factor authentication under Settings > Security. We support authenticator apps and SMS codes. If you lose your device, use one of your ten recovery codes to sign in and reset it.'),
    ('Data Export', 'Account owners can export all tickets and documents as CSV from Settings > Data. Exports are emailed within 15 minutes and the download link works for 48 hours.'),
    ('Support Hours', 'Our support team answers tickets Monday to Friday, 9am to 6pm Eastern Time. Urgent outages are monitored around the clock. Replies to normal tickets arrive within one business day.'),
    ('Cancellation', 'You can cancel your subscription anytime from Billing > Cancel plan. Access continues until the end of the paid period. We do not charge cancellation fees.'),
    ('Damaged or Missing Items', 'If an order arrives damaged or items are missing, send a photo and your order number within 14 days. We will ship a replacement at no cost or issue a refund.'),
    ('Invoices and Receipts', 'Invoices are emailed after every payment and are available under Billing > History. To change the company name or tax ID on an invoice, contact support with the invoice number.')
    ) v(title, content)
)
INSERT dbo.documents (title, content)
SELECT title, content FROM d WHERE NOT EXISTS (SELECT 1 FROM dbo.documents x WHERE x.title = d.title);
GO

-- The 12 first demo tickets were replaced by per-customer past tickets (db/seed_demo_team.py). Remove the old rows
-- on databases that still have them. A row goes only if its email, subject AND body all match the old seed text
-- exactly (same case, no extra spaces) and nobody has worked on it: no reply, outbox row, attachment or assignee. Anything else stays.
DELETE t FROM dbo.tickets t
WHERE EXISTS (SELECT 1 FROM (VALUES
    ('ana@example.com', 'Refund for my order', 'I bought the pro plan 12 days ago and it does not fit our needs. Can I get my money back?'),
    ('bo@example.com', 'Cannot log in', 'I forgot my password and the reset email never arrives. This is blocking my whole team!'),
    ('cy@example.com', 'Where is my package?', 'Ordered a week ago with standard shipping and nothing yet. Very frustrated.'),
    ('di@example.com', 'Upgrade question', 'How do I move from Basic to Pro, and will I be charged twice?'),
    ('eli@example.com', 'Lost my phone, locked out of 2FA', 'I got a new phone and my authenticator app is gone. I cannot sign in and I have a client demo in an hour.'),
    ('fay@example.com', 'Need all my data', 'We are leaving for another vendor next month. How do I export all of our tickets and documents?'),
    ('gus@example.com', 'Package arrived broken', 'The box was crushed and the screen is cracked. Order 48213. What do I do?'),
    ('hana@example.com', 'Cancel my subscription', 'Please cancel my plan. Will I be charged again before it ends?'),
    ('ivan@example.com', 'Wrong company name on invoice', 'Our accountant says the last invoice has the wrong company name and no tax ID. Can you reissue it?'),
    ('jo@example.com', 'App returns 500 error', 'Every page shows an Internal Server Error since this morning, for our whole office. We cannot work at all.'),
    ('kim@example.com', 'Do you have a mobile app?', 'Is there an Android or iOS app, or only the website? Also curious about on-premise options.'),
    ('lee@example.com', 'Great service', 'Just wanted to say thanks. Your team fixed my issue within minutes last week.')
    ) o(customer_email, subject, body)
    WHERE o.customer_email = t.customer_email COLLATE Latin1_General_100_BIN2 AND o.subject = t.subject COLLATE Latin1_General_100_BIN2
      AND o.body = t.body COLLATE Latin1_General_100_BIN2
      AND DATALENGTH(CAST(o.customer_email AS NVARCHAR(MAX))) = DATALENGTH(t.customer_email)
      AND DATALENGTH(CAST(o.subject AS NVARCHAR(MAX))) = DATALENGTH(t.subject)
      AND DATALENGTH(CAST(o.body AS NVARCHAR(MAX))) = DATALENGTH(t.body))
  AND t.assigned_to IS NULL
  AND NOT EXISTS (SELECT 1 FROM dbo.replies r WHERE r.ticket_id = t.id)
  AND NOT EXISTS (SELECT 1 FROM dbo.outbox x WHERE x.ticket_id = t.id)
  AND NOT EXISTS (SELECT 1 FROM dbo.ticket_attachments a WHERE a.ticket_id = t.id);
GO
