---
description: Lint and run every test (backend and frontend), then summarise the result and whether it is safe to deploy
argument-hint: "[--skip-frontend]"
---

Run the OpsPilot pre-deployment check from the repo root, in this order:

1. Lint: `.\.venv\Scripts\python -m ruff check backend mcp_server db evaluations`. If it fails, report the findings and stop.
2. Full test report: `cd evaluations; ..\.venv\Scripts\python run_report.py $ARGUMENTS`. It is free and makes no Claude calls.
3. Read the report file it prints (under `evaluations/reports/`) and tell me:
   - the status (PASS, FAIL or PARTIAL) and the counts for backend, frontend and skipped;
   - for a FAIL, each failing test, its feature and the reason; do not suggest deploying;
   - for a PARTIAL, which suite did not run and why; it is not a deploy approval;
   - any feature the report marks "NO TESTS".
4. State that skipped live evals mean AI quality is not covered by a PASS.

Do not edit, skip or weaken any test to get a PASS, and do not edit files in `evaluations/reports/`.
