---
paths:
  - "frontend/**"
---

# Frontend

- React + Vite; the dev server proxies `/api` to port 8000 (`vite.config.js`), so the backend must be running. Layout follows `UI designs/`.
- Show nothing rather than an invented number for what the backend can't do yet (caching figures, eval accuracy). Colour never carries meaning alone: pills and statuses show their text.
- All backend calls go through `src/api.js`, never `fetch` in components. It turns FastAPI validation errors into readable messages and sends uploads as `FormData` without a JSON content type.
- Nobody types a reviewer name: the signed-in user is the actor and the server records it. Drafts are editable, but sending only happens through the approve endpoint.
- Show server error messages; never display or store an API key.
- `useStoredState` must keep working when storage is blocked.
- `App.jsx` is the sidebar shell: the ticket list loads once and filters in the page; a ticket opens as its own page. Shared: `hooks.js` (`useLoad` with polling, `useStoredState`, `ago`), `components.jsx` (`PageHeader`, `Badge`, status labels).
- Changing behaviour means changing a test: `npm test` and `npm run build` must both pass.
- **Sign-in (built, Step 1):** `App.jsx` asks `GET /api/auth/me`, shows `pages/Login.jsx` when signed out, a placeholder for a customer, and the support shell otherwise. The shell filters the sidebar by role (lead-only: Analytics, Usage, Audit log) and has a top bar with the user, role label and Sign out. `api.js` returns to the login page on a 401 (`setUnauthorizedHandler`). Fonts (Inter, Poppins) are self-hosted from `@fontsource`, so the app contacts no outside service.
  - The login page leaves out passkey, SSO, forgot password and the remembered-user card (not built); "Keep me signed in" starts unticked.
- **Customer portal (built, Step 4):** `pages/Portal.jsx` (My tickets, Raise a ticket, ticket view; `portal-*` classes in `styles.css`) replaces the customer placeholder. It shows only the stage, team label, the customer's own text and sent replies; no reply box, no company name. The consent tick for AI-read files is unticked by default. A 429 shows the reset time from `resets_at` in the browser's local time (`api.js` errors carry `status` and `resetsAt`). The ops New ticket form has a customer-account dropdown and says who will see the ticket.
- **Ops Tickets screens (built, Step 5):** the Tickets list and ticket page follow design 7 (`tk-*` classes). Needs a lead is every open ticket with no assignee. Specialists open on My queue, the lead on All tickets; the batch analysis panel is lead-only. Approve, reject and regenerate are disabled with the reason in words when `can_decide` is false. Not built from the design: greeting and summary, next best action, bulk approve, SLA and due times, Snooze, cost and insight tiles, Manager view, Ctrl K, Export CSV, pagination. The other ops pages keep their older look.
- **Tickets list restyle (built, design 7):** `src/tokens.css` is the one shared token file (palette values unchanged, plus type, spacing, radius, shadow, glass and chip colour pairs); import it before `styles.css`. The list uses `tk-*` classes only and leaves the generic `table`, `.stat`, `.chip`, `.badge` rules alone, because other pages use them. The page is capped at 1440px (`main.tk-page`); the table is `table-layout: fixed` with no minimum width.
  - Built: greeting, KPI tiles, tabs (arrow keys, Home, End), team load, segmented status control, search by number, AI summary and Next step columns (`nextStep` maps status and owner to a label; it only opens the ticket), and worded loading, error, stale-refresh and empty states.
  - Left out (no data or feature): since-you-last-checked, next best action, bulk approve, SLA and due times, Snooze, cost and insight tiles, Manager view, Ctrl K, bell, Export CSV, pagination, selection checkboxes, "Claude suggests", the dark tile.
  - Follow-ups for the shell restyle: glass top bar, the yellow API-key banner and the sidebar "Claude API not configured" text (both still say Claude), plus the New ticket form and ticket page wording.
- **Planned for later (Requirement 1):** restyling the other ops pages.
  - UI words: "Specialist", "Ops lead", "My queue", "Needs a lead" (badge count), "Assigned to". Never "agent" for a person.
  - Build only from the three final designs in `UI designs/newdesigns/` (login, ops Tickets "7 · Modern SaaS" as the reference for every ops screen, customer portal). Designs use sample data: wire real API data, never copy sample names or numbers. Leave out or disable anything not built (passkey, SSO, Manager view tiles) and list it in the plan. Keep labels, contrast, focus rings and reduced motion.
  - Specialists see Tickets, Ask Docs, Documents (read only) and Outbox; the ops lead sees everything; customers see only the portal, which never shows analysis, priority, drafts, assignee names or reasons.
