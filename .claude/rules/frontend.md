---
paths:
  - "frontend/**"
---

# Frontend

- React with Vite. Pages are in `src/pages/*` (Tickets, Documents, Outbox, Audit, Analytics, Usage); shared hooks are in `src/hooks.js` (`useLoad` with polling, `useStoredState`).
- All backend calls go through `src/api.js`. Do not call `fetch` from components. `api.js` turns FastAPI validation errors into readable messages and sends file uploads as `FormData` without a JSON content type.
- The dev server proxies `/api` to port 8000 (`vite.config.js`); the backend must be running.
- Approve and reject need a non-empty reviewer name (kept in localStorage); it is the `actor` in the audit log. Keep the buttons disabled without one.
- Show server error messages to the user; do not swallow them. Never display or store an API key in the UI.
- Reply drafts are editable but never sent automatically: sending only happens through the approve endpoint.
- `useStoredState` must keep working when storage is blocked.
- Change behaviour, change a test: `cd frontend; npm test` and `npm run build` must both pass.
