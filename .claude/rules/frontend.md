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
