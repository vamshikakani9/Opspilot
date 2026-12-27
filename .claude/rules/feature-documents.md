---
paths:
  - "backend/app/ask_docs.py"
  - "backend/app/search.py"
  - "backend/app/extract.py"
  - "frontend/src/pages/AskDocs.jsx"
  - "frontend/src/pages/Documents.jsx"
---

# Documents: upload, search, Ask Docs, Use in a reply

- **Document upload:** `POST /api/documents/upload` (multipart, needs `python-multipart`) via `backend/app/extract.py`.
  - Text: .txt/.md/.markdown/.csv/.log/.json (UTF-8; UTF-16 only with a BOM; else cp1252).
  - .pdf via `pypdf` (text layer only; scanned PDFs rejected with an explanation).
  - .docx: paragraphs and table cells read from `word/document.xml` with regexes (no XML parser, nothing executed; 20 MB inflate cap).
  - Not supported: .doc (rejected), OCR.
  - Limits: 5 MB file, 100,000 characters (same as the document field). Failures are 422 with a readable reason and create nothing. Audited as `document_uploaded`.
- **Doc search** (`backend/app/search.py`): LIKE fetches candidates, ranked in Python (title hits 3x, plural stemming). SQL Server Express here has no Full-Text Search (`FULLTEXTSERVICEPROPERTY('IsFullTextInstalled')` = 0). Swap for embeddings later; `agent.search_docs` just calls it.
- **Ask Docs (BR-05, BR-06):** `POST /api/ask-docs` streams server-sent events (`documents`, `text`, `done`, or `error`: once streaming has started an HTTP error is impossible) from `app/ask_docs.py`.
  - `search.search` picks up to 5 documents; one over 12,000 characters is cut to the passages best matching the question.
  - No match: answer is the fixed sentence `ask_docs.NOT_FOUND` and Claude is not called. The sentence in the prompt and `NOT_FOUND` must stay identical (unit test checks).
  - Otherwise passages go to Claude as numbered data (`untrusted.wrap_sources`; question through `redact_pii` and `wrap`) with `ask_docs_system` / `ask_docs_user` v1 (task `ask_docs`: low effort, 3000 tokens); Claude cites `[n]`. No tools offered; nothing stored.
  - After the stream `check_answer` removes citations naming no provided document and cuts a not-found reply down to the fixed sentence. The `done` event carries the checked answer, cited sources, and a `warning` when an answer cites nothing.
  - Each question audited as `ask_docs` (counts and prompt versions, not its text).
  - UI `AskDocs.jsx` reads the stream via `api.askDocs`; each question stands alone (earlier turns not sent).
- **Use in a reply (BR-07):** `POST /api/tickets/{id}/replies` (`draft` text, optional `source_doc_ids`; the signed-in user is the actor) saves text a person chose (here an Ask Docs answer, `[n]` markers removed by the UI) as a `pending` reply and sets the ticket `drafted`.
  - Never sent directly: goes through the normal approve endpoint.
  - 409 for a resolved ticket or one already having a pending draft. Only ids of existing documents are stored in `replies.sources`. Audit `reply_from_docs` (steps: "Draft added from Ask Docs").
  - Ask Docs offers it after a found answer: ticket picker of open tickets, then "Open ticket" via `App`'s `openTicket` hand-off to `Tickets`' `openId`.
