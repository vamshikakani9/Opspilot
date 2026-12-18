---
paths:
  - "evaluations/**"
  - "frontend/src/**/*.test.*"
  - "frontend/src/__tests__/**"
---

# Tests

- Run from `evaluations/`: `..\.venv\Scripts\python run_report.py` before any deployment or new feature (the `test-report` skill). Exit code 0 is the only PASS.
- **Every test file must be listed in `evaluations/features.py`** (`FILE_FEATURE`, plus `RULES` if it spans features), or the whole run aborts. Each test belongs to exactly one feature.
- Never skip, delete or weaken a failing test to get a PASS. Fix the cause, or explain why the test itself is wrong.
- New behaviour gets a test in the same change. Prefer the real database and a scripted fake Claude client (`helpers.py`) for integration tests; keep `tests/unit` free of the database and network.
- Integration tests use the real `opspilot` database and must clean up after themselves (`make_ticket`, `side_effect_cleanup`, or an explicit `finally`).
- Files containing SQL like `DROP TABLE` as test input must be created with the Write tool, not a shell heredoc: the Claude Code Bash hook blocks that text.
- Live evals (`tests/evaluation`, `-m live`) call real Claude and cost money. Never run them without the user's say-so; they are skipped without `RUN_LIVE_EVALS=1` and a real key. A PASS does not cover them.
- Do not hand-edit anything in `evaluations/reports/`.
- Frontend tests use vitest with Testing Library (`cd frontend; npm test`). Mock `../api.js`, not `fetch`, in component tests; test the API client separately. Node's own `localStorage` shadows jsdom's, so `src/test-setup.js` provides a replacement.
