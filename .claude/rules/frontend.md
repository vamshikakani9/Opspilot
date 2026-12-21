---
paths:
  - "frontend/**"
---

# Frontend

- React + Vite; the dev server proxies `/api` to port 8000 (`vite.config.js`), so the backend must be running. Layout follows `UI designs/`.
- Show nothing rather than an invented number for what the backend can't do yet (caching figures, eval accuracy). Colour never carries meaning alone: pills and statuses show their text.
- All backend calls go through `src/api.js`, never `fetch` in components. It turns FastAPI validation errors into readable messages and sends uploads as `FormData` without a JSON content type.
- Approve and reject need a non-empty reviewer name (kept in localStorage; it is the audit `actor`): keep the buttons disabled without one. Drafts are editable, but sending only happens through the approve endpoint.
- Show server error messages; never display or store an API key.
- `useStoredState` must keep working when storage is blocked.
- `App.jsx` is the sidebar shell: the ticket list loads once and filters in the page; a ticket opens as its own page. Shared: `hooks.js` (`useLoad` with polling, `useStoredState`, `ago`), `components.jsx` (`PageHeader`, `Badge`, status labels).
- Changing behaviour means changing a test: `npm test` and `npm run build` must both pass.
- **Planned, not built until Steps 1, 4 and 5 (Requirement 1):** the reviewer-name rule above is replaced by real sign-in.
  - A login page (design in `UI designs/newdesigns/`), a shell that shows pages by role, and a customer portal; `api.js` sends the session cookie and returns to the login page on 401. The typed reviewer box goes.
  - UI words: "Specialist", "Ops lead", "My queue", "Needs a lead" (badge count), "Assigned to". Never "agent" for a person.
  - Build only from the three final designs in `UI designs/newdesigns/` (login, ops Tickets "7 · Modern SaaS" as the reference for every ops screen, customer portal). Designs use sample data: wire real API data, never copy sample names or numbers. Leave out or disable anything not built (passkey, SSO, Manager view tiles) and list it in the plan. Keep labels, contrast, focus rings and reduced motion.
  - Specialists see Tickets, Ask Docs, Documents (read only) and Outbox; the ops lead sees everything; customers see only the portal, which never shows analysis, priority, drafts, assignee names or reasons.
