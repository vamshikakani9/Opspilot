---
name: test-report
description: Run every OpsPilot test (backend and frontend) and write the dated Markdown report in evaluations/reports. Use before any deployment or new feature, when asked to test everything, check what passed or failed, or see past test runs.
---

# Test report

1. Run from `evaluations/` (free, no Claude calls, about 70 seconds; needs SQL Server running and migrated, see `setup-database`):
   ```
   ..\.venv\Scripts\python run_report.py
   ```
   It writes `evaluations/reports/<date>_<time>_<PASS|FAIL|PARTIAL>.md` and adds a row to `evaluations/reports/HISTORY.md`.
2. Read the printed result and the report, then tell the user:
   - the status and the counts (backend, frontend, skipped);
   - for **FAIL**: each failing test, its feature, and the reason (the report's "Failures" section has the details). Do not call it done and do not suggest deploying;
   - for **PARTIAL**: which suite did not run and why (the Summary table says). A PARTIAL is not a deploy approval;
   - features with "NO TESTS" in the feature table.
3. Say plainly that skipped live evals mean AI quality (triage accuracy, grounded drafts) is not covered by a PASS.

Exit code: 0 = PASS, 1 = FAIL, 2 = PARTIAL. Only 0 means the tests allow a deployment.

## Other ways to run
- One feature: `..\.venv\Scripts\python -m pytest -m documents -q` (names are the keys of `FEATURES` in `evaluations/features.py`; combine with `-m "triage or drafting"`).
- Backend only, no report: `..\.venv\Scripts\python -m pytest -q`. Frontend only: `cd frontend; npm test`.
- Past runs: read `evaluations/reports/HISTORY.md` (newest first), then open the linked report.
- Live Claude evals (spends money): `run_report.py --live` asks for confirmation first. Follow `evaluations/LIVE_RUN.md` and ask the user before running it.

## Rules
- Every test must belong to a feature. A new test file must be added to `FILE_FEATURE` in `evaluations/features.py` (and to `RULES` if it spans features), or the whole run aborts with a message naming the file.
- Never edit or delete files in `evaluations/reports/` by hand; they are the record of past runs. Each run adds new files. Commit the new report with the change it covers, after committing the code, so the report's commit id is clean.
- Do not skip, delete or weaken a failing test to get a PASS. Fix the cause, or tell the user why a test is wrong.
- Integration tests use the real `opspilot` database and clean up after themselves. Do not run them against a database holding real data without asking.
