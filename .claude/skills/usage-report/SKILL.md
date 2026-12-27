---
name: usage-report
description: Report OpsPilot's Claude API token usage, cost, latency and errors from the api_usage table. Use when asked about spend, tokens, costs, slow calls or API errors.
---

# Usage report

1. Run from `backend/` (default 30 days; pass a number of days to change it):
   ```
   ..\.venv\Scripts\python -m usage_tracking.usage_dashboard 30
   ```
   The same data is available at `GET /api/usage/summary?days=30` and in the Usage tab.
2. Summarize: total requests, tokens, cost, average latency, error count, and which feature (`triage`, `draft`, `analytics`) costs the most. Call out any errors with their messages (query `api_usage` where `status='error'`).
3. Cost is computed from `backend/usage_tracking/cost_calculator.py` `PRICING`. If a model shows $0 cost, it is missing from that table: add it from current published prices instead of guessing.

## Rules
- Read-only. Do not edit or delete `api_usage` rows unless the user asks.
- This skill makes no Claude calls and spends nothing.
