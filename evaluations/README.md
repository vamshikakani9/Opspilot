# evaluations

Validates OpsPilot's quality, accuracy and reliability. Run everything from this folder with the project venv.

```
tests/
  unit/          pure logic: prompts, cost and token math, hooks, SQL validation, agent tool list. No DB, no network.
  integration/   real SQL Server + backend + MCP server, with a scripted fake Claude client. Free.
  evaluation/    AI quality: triage accuracy, grounded drafts, deferring to humans, prompt-injection safety,
                 edge inputs, analytics tool choice. Live tests call Claude and cost money.
```

## Commands

```
cd evaluations
..\.venv\Scripts\python -m pytest                      # unit + integration + offline eval checks (free); live evals skipped
..\.venv\Scripts\python -m pytest tests/unit           # one layer
..\.venv\Scripts\python -m pytest tests/unit/test_hooks.py::test_draft_is_trimmed   # one test

$env:RUN_LIVE_EVALS = "1"                              # PowerShell; needs a real ANTHROPIC_API_KEY in .env
..\.venv\Scripts\python -m pytest tests/evaluation -m live -s
```

## Before any deployment or new feature: run the full report

```
cd evaluations
..\.venv\Scripts\python run_report.py                  # backend + frontend, free; writes a dated report
..\.venv\Scripts\python run_report.py --live           # also the live Claude evals (asks first; spends money)
```

Each run writes `reports/<date>_<time>_<PASS|FAIL|PARTIAL>.md` (every test, grouped by feature, with failure details and
backend coverage) and adds a row to `reports/HISTORY.md` (newest first: which date, which commit, pass/fail counts).
The exit code is the deploy gate: **0 = PASS**, 1 = FAIL, 2 = PARTIAL (a suite did not run, e.g. `--skip-frontend`).
Skipped tests (live evals without a key) are listed separately and never counted as passes. Reports are kept in git so
the history is shared; CI uploads the same report as a build artifact.

**Features.** Every test belongs to exactly one feature, set in `features.py` (a file default, plus name rules for mixed
files). That drives `pytest -m <feature>` (e.g. `-m documents`, `-m "triage or drafting"`) and the report's feature
table. A new test file that is not listed in `features.FILE_FEATURE` makes the whole run fail with a message saying so.
Feature names: see `FEATURES` in `features.py`.

## Notes
- Integration and evaluation tests use the real `opspilot` database. Temporary tickets and the audit/usage rows a test creates are deleted afterward (`make_ticket` and `side_effect_cleanup` in `conftest.py`). Run `setup-database` first.
- Live evals are skipped unless `RUN_LIVE_EVALS=1` and the key looks real. A full live run is roughly 20 Claude calls.
- The eval dataset is `tests/evaluation/dataset.json`. Add cases there; accuracy floor is `ACCURACY_FLOOR` in `test_live_quality.py`.
- When you change a prompt (`new-prompt-version` skill), re-run the live evals and compare against the previous version via `PROMPT_VERSION_<NAME>`.
