---
paths:
  - "backend/app/ai_health.py"
  - "backend/app/ai_health_config.py"
  - "backend/usage_tracking/usage_context.py"
  - "db/migrations/028_ai_health.sql"
  - "frontend/src/pages/AIHealth.jsx"
  - "evaluations/tests/**/*ai_health*"
---

# AI Health page

- Read-only page for both ops roles (customers 403). Team-level numbers only: never per-person edit rates, hold counts or names.
- All thresholds, the minimum sample (`MIN_SAMPLE`) and the reason groups live in `ai_health_config.py`; never hard-code them elsewhere. A metric below the minimum sample gets no tile (it is listed as "Waiting for more data"); a previous period below it gives no change figure. Every tile shows its count next to the percentage. No trend lines. Money is 2 decimals, counts have thousands separators.
- Periods are UTC days and labelled so ("Today (UTC)"), matching the cost cap.
- Numbers come from queries on `audit_log`, `replies`, `tickets`, `chat_*`, `photo_assessments` and `api_usage`; do not add per-request logging for them. `opspilot_ro` must not get `api_usage` or `audit_log`.
- `replies.ai_original_draft` is set once where the AI writes a draft (agent `draft_reply`, reviewer hold, live-chat hand-off draft, photo draft, auto-send hold when not a fixed text) and never overwritten. `main.add_reply` ("draft from documents") stays NULL on purpose: a person chose that text. Old rows stay NULL = "not measured".
- Cost per ticket uses `api_usage.ticket_id` / `chat_session_id`, set through `usage_context` (a context variable); binding must never change what is sent to the AI.
- Prompt caching: only `agent.cached_system()` in the draft loop (about 1,440 tokens with tools; the model minimum is 512). A new marker needs a measured prefix above the minimum and a test that the request differs only by `cache_control`.
- User-facing text says "AI", never "Claude".
