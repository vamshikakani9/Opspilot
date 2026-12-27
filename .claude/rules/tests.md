---
paths:
  - "evaluations/**"
  - "frontend/src/**/*.test.*"
  - "frontend/src/__tests__/**"
---

# Tests

- Before any deployment or new feature, from `evaluations/`: `..\.venv\Scripts\python run_report.py` (skill `test-report`); only exit 0 is PASS. Never hand-edit `evaluations/reports/`.
- Every test file is listed in `evaluations/features.py` (`FILE_FEATURE`, plus `RULES` if it spans features) or the whole run aborts; each test belongs to one feature (`pytest -m <feature>`).
- Never skip, delete or weaken a failing test to get a PASS: fix the cause, or explain why the test is wrong.
- New behaviour gets a test in the same change. Integration tests use the separate `opspilot_test` database (below) and a scripted fake Claude client (`helpers.py`) and clean up after themselves (`make_ticket`, `side_effect_cleanup`, or an explicit `finally`); `tests/unit` uses no database or network.
- **Test database:** tests never touch the dev database. `conftest.py` swaps `DB_CONN` for the dev name plus `_test` (`db/testdb.py`) before the app loads, builds it with `db/migrate.py` and the seed on every run (also `python db\migrate.py --test-db`), and exits with code 3 if the name does not end in `_test`. Never loosen that check or point a test at `opspilot`; a test that calls many routes must use non-numeric ids or fakes, because calls that pass the role check run for real. Incident record: `docs/decisions.md`.
- Run: `cd evaluations; ..\.venv\Scripts\python -m pytest`; one test: `pytest tests/unit/test_hooks.py::test_draft_is_trimmed`; coverage: add `--cov=../backend --cov=../mcp_server --cov=../db`.
- Files containing SQL like `DROP TABLE` as input must be created with the Write tool, not a shell heredoc (the Bash hook blocks that text).
- **Live evals** (`tests/evaluation`, `-m live`) call real Claude and cost money: never run them without the user's say-so. They need `RUN_LIVE_EVALS=1` and a real key (`pytest tests/evaluation -m live -s`); dataset `tests/evaluation/dataset.json`; first run per `evaluations/LIVE_RUN.md`, cost first via `evaluations/estimate_live_cost.py`. A PASS does not cover them.
- **Triage eval runs (BR-16):** `cd evaluations; ..\.venv\Scripts\python run_evals.py --check` (free) says whether the live triage eval is due: never run, or the triage prompt version or model differs from the last recorded run (`usage_tracking/eval_results.py`, table `eval_results`, migration 007).
  - `run_evals.py` alone shows status and estimated cost, then stops; `--yes` runs only `test_triage_accuracy` against real Claude (spends money); `--force` reruns when nothing changed.
  - `test_triage_accuracy` saves its score before asserting the 75% floor. `run_report.py` records the status in every report (informational, never changes PASS/FAIL).
- Frontend: vitest + Testing Library (`cd frontend; npm test`). Mock `../api.js`, not `fetch`, in component tests; test the API client separately. Node's `localStorage` shadows jsdom's, so `src/test-setup.js` replaces it.
