---
paths:
  - "backend/app/photo_check.py"
  - "backend/app/photo_store.py"
  - "backend/app/photo_routes.py"
  - "backend/prompts/photo_check_*/**"
  - "db/migrations/027_photo_damage_check.sql"
  - "frontend/src/pages/PhotoAssessment.jsx"
  - "evaluations/tests/**/*photo*"
---

# Photo damage check

- The AI fills the strict `record_photo_assessment` form only; the customer reply is built in code (`photo_check.compose`) from fixed lines and `phrase()`-cleaned fields. Never pass model prose to the customer; never add wording with denial, refund or claim words (`reply_problem` guard, tested).
- No ticket is created by a check. The photo and assessment link to the ticket on Create a ticket (`photo_store.link_session_to_ticket`). On the ticket form the reply is a pending draft, never sent.
- The picture is resized and re-encoded (`photo_store.clean`) before the AI or the disk; the AI is called only with the consent tick; the DB holds no bytes.
- Customer text says "AI", never the vendor or model; no internals (confidence, reviewer) to customers.
- Confirm and Override are for the assignee or lead only, audited, and change no order or money.
- Switch `photo_check` is off by default; 3 checks per customer per UTC day.
