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
