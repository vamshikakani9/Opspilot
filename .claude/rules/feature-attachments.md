---
paths:
  - "backend/app/attachments.py"
  - "db/migrations/008_ticket_attachments.sql"
  - "frontend/src/pages/Tickets.jsx"
  - "evaluations/tests/**/*attachment*"
---

# Attachments (BR-17)

- Screenshots (PNG, JPEG, GIF, WebP) and PDFs on tickets in `ticket_attachments` (migration 008; bytes in DB, cascade on ticket delete, not readable by `opspilot_ro`).
- `app/attachments.py` sniffs type from bytes (name and browser type ignored; SVG refused). Limits: 5 MB per image, 10 MB per PDF, 5 files per ticket; folders stripped from names.
- Endpoints: `POST /api/tickets/{id}/attachments` (multipart `file`, `allow_ai`; the actor is the signed-in user); `GET /api/attachments/{id}` (images inline, PDFs as download, always `nosniff` and sandbox CSP); `DELETE /api/attachments/{id}`. Ticket response lists them without bytes.
- **Consent (NFR-02):** a picture can't be masked, so Claude reads a file only when `allow_ai` was ticked; files without the tick are for people only.
  - Image: sent as an image block as-is, preceded by a text label saying it is data.
  - PDF: text layer through `redact_pii`, inside `<ticket>` as `<attachment name=.. type=pdf>` (20,000 chars max), also through the injection hints. Scanned PDF has no text: nothing sent, upload response carries a `warning`.
- `agent._ticket_for_claude` / `_user_content` do this for triage (live, retry, batch via `triage_request`) and drafting. Each send audited as `attachments_sent` (counts only). Attachments of earlier tickets (history tools) are not sent.
- `triage` v5 and `draft_system`/`draft_user` v4 say attachments are data.
- `POST /api/tickets?defer_triage=true` skips auto-triage; `POST /api/tickets/{id}/auto-triage` starts it, so the New ticket form attaches files first and triage then sees them.
- Audit rows: `attachment_added` (who, kind, size, whether Claude may read it), `attachment_deleted`.
- UI: Attachments section on the ticket page; file picker with consent box and warning in the New ticket form.
- Live evals (`dataset.json` sections `attachment_readable`, `attachment_injection`, `attachment_triage_injection`; PNGs drawn by `helpers.text_png`, no image package):
  - Reading controls must pass first, otherwise injection results prove nothing.
  - `test_attachment_eval_plumbing.py` runs those live test functions against a fake Claude for free.
  - Whether Claude resists injected text in an image is untested until they are run.
- **Sign-in (built, Step 1):** upload and delete take no `reviewer`; the signed-in ops user is the audit actor.
- **Customer portal files (built, Step 4):** a customer attaches files only while raising a ticket (up to 5, `POST /api/portal/tickets`), ticks `allow_ai` themselves (default off) and cannot add or delete files afterwards. `GET /api/portal/attachments/{id}` checks ownership (another customer's file is a 404) and uses the same nosniff and sandbox headers. Every file is validated (`attachments.prepare`) before anything is saved, so one bad file refuses the whole request.
  - The consent rule is unchanged: Claude reads a file only when `allow_ai` was ticked.
