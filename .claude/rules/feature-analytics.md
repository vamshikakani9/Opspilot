---
paths:
  - "backend/app/analytics.py"
  - "backend/app/result_table.py"
  - "frontend/src/pages/Analytics.jsx"
---

# Analytics API, table and chart (BR-11)

- `backend/app/analytics.py`: backend is the MCP *client*; spawns `mcp_server/server.py` as a stdio subprocess per question, forwards its tools to Claude, runs the tool loop. (The server's read-only rules are in `mcp-and-readonly-sql.md`.)
- `POST /api/analytics/ask` returns `{answer, queries:[{sql, ok}], table}`; the page shows SQL on request. `analytics.ask_detailed` returns all three; `ask_with_sql` drops the table; `ask` returns just the text.
- `table` is `{columns, rows, total_rows}` parsed by `app/result_table.py` from the raw text of the last `run_select` that returned more than a single value (a later lone count does not erase it).
  - Rows masked with `redact()`, capped at 50 (`total_rows` keeps the real count).
  - Parse gives up (`table: null`) when a row's cell count differs from the header (value containing ` | ` or a line break).
  - Numbers therefore come from the database, never Claude's wording; Claude's own tool result is unchanged.
- `Analytics.jsx` draws a plain-element bar chart (`chartFrom`: a text label column plus exactly one non-negative number column, 2 to 12 rows) with a Show/Hide table toggle, otherwise just the table; the chart has an `aria-label` listing every value.
- `analytics_system` v3 tells Claude the page draws the rows: write a short headline and end with one label-and-number query.
