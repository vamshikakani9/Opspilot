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

## Notes
- Integration and evaluation tests use the real `opspilot` database. Temporary tickets and the audit/usage rows a test creates are deleted afterward (`make_ticket` and `side_effect_cleanup` in `conftest.py`). Run `setup-database` first.
- Live evals are skipped unless `RUN_LIVE_EVALS=1` and the key looks real. A full live run is roughly 20 Claude calls.
- The eval dataset is `tests/evaluation/dataset.json`. Add cases there; accuracy floor is `ACCURACY_FLOOR` in `test_live_quality.py`.
- When you change a prompt (`new-prompt-version` skill), re-run the live evals and compare against the previous version via `PROMPT_VERSION_<NAME>`.
