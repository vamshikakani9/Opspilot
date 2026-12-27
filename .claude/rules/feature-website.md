---
paths:
  - "website/**"
  - "db/load_help_articles.py"
  - "backend/app/portal.py"
---

# Lumo website and customer sign-up (BR-26)

- `website/` (React + Vite, port 5174) is the fictional Lumo brand's customer site. **No OpsPilot branding anywhere** (a test scans the source). It calls only the customer API through the Vite proxy, so the session cookie is first-party; every response shape in `portal.py` stays as it is (customers never see category, priority, AI confidence, checks or reasons). Use "AI" in all user-facing text.
- Origin check: `config.WEBSITE_ORIGINS` (env `WEBSITE_ORIGINS`, default `http://localhost:5174,http://127.0.0.1:5174`) is added to `auth.APP_ORIGINS` and to CORS. Nothing else in auth changes. OpsPilot and the website share the cookie name `opspilot_session` on one host, so demos open them on different hosts (`localhost` and `127.0.0.1`), or signing in on one signs out the other.
- `POST /api/portal/signup` (public): customer role only (a `role` in the body is ignored), bcrypt, password 8 to 128 characters (sign-up only; login is unchanged), username 3 to 32 of `[a-z0-9._-]` stored lower-case, one generic 409 for a taken username or email, 5 attempts per address per 10 minutes (429, counted in `login_attempts` under `signup:<address>`), signs the new account in, audits `customer_signup`. No email check (demo; see `docs/decisions.md`).
- Help articles: `website/content/help/*.md` (header with title, topic, order, minutes, summary; then the body) feed both the site and OpsPilot Documents (titles `Lumo Help: <title>`). `db/load_help_articles.py` loads them through the lead-only documents API: idempotent, never touches other documents. Articles must pass `auto_reply._reply_problem` (no blocked topic, promise, date or `[PLACEHOLDER]`); a test enforces it. Two facts are invented for the demo (the language list and "within 3-5 working days"); every other gap stays a placeholder and auto-reply blocks any reply that copies one.

- Sign-up is limited per client address by `SIGNUP_RATE_LIMIT_PER_HOUR` (default 30 = 5 per 10 minutes, counted in 10-minute windows, successful or not; 1 to 10000, bad values fall back to 30). Development and demos raise it in the local environment file because every sign-up comes from 127.0.0.1.
- Forgot password (`/forgot-password`) and Reset password (`/reset-password?token=`) are always available (BR-27 A2); the API answers every request with the same sentence, and only in development it adds `demo_link`. See `docs/decisions.md`.
- The Account page lets a customer pause for one month or cancel at the end of the period (confirm step, 24-hour undo, no refunds); the same two buttons appear on a ticket card when the AI offered them (BR-27 A3). Customers never see AI wording; the `plan_change` switch affects only the AI offer.
- The customer can change the delivery address of an unshipped order from the Orders page or a ticket card (BR-27 A4): typed into a form that starts empty, password re-entered, confirm step, 24-hour undo. No API returns an address, ever; the address never goes through the AI, audit log, ops screens or emails.
- The Account page and an invoice card on a ticket offer "Send me a copy" of an invoice (BR-27 A5): confirm step naming the masked account email and saying it cannot be taken back; the copy goes only to the email on the account.
