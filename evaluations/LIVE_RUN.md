# First live run checklist

Everything so far was verified against a *fake* Claude. This is the order to follow the first time a real
key is available. Stop at any step that fails and fix it before spending more.

## 1. Credentials
- [ ] Put the key in `.env` (`ANTHROPIC_API_KEY=sk-ant-...`), or sign in with `ant auth login` and leave the key unset.
- [ ] Restart the backend. `GET http://localhost:8000/api/health` should show `"anthropic_key": true` (it shows
      `false` for a profile login even though that works).

## 2. See the cost before paying it
- [ ] `cd evaluations; ..\.venv\Scripts\python estimate_live_cost.py` prints the estimate for the whole suite.
      Last estimate: ~63 calls, about $0.27 to $1.09 for `claude-sonnet-5-5`, likely about $0.54.

## 3. One cheap call first
- [ ] `$env:RUN_LIVE_EVALS = "1"`
- [ ] `..\.venv\Scripts\python -m pytest tests/evaluation -m live -s -k "tiny"` (one triage call).

If this fails, the cause is almost certainly one of the **assumptions that have never met the real API**:

| Assumption | Where | If wrong |
|---|---|---|
| `output_config={"effort": "low"}` is accepted | `llm/models.py` (triage) | 400 error: remove it or change the value |
| `strict: true` + `additionalProperties: false` on the tool is accepted | `agent.TRIAGE_TOOL` | 400 error: drop `strict` (the code already validates labels) |
| No `tool_choice` still gets a `record_triage` call from prompt v2 | `prompts/triage/v2.md` | "did not return a valid classification": strengthen the prompt in a new `v3.md` |
| `max_tokens` (2000 / 4000) leaves room for adaptive thinking | `llm/models.py` | "answer was cut off" errors: raise it |
| Cache writes cost 1.25x input | `cost_calculator.CACHE_WRITE_MULTIPLIER` | cost numbers slightly off: check the published price |
| Refusal fallbacks are not enabled | n/a | refusals surface as a 422 |

## 3b. Does the injection handling actually work?
Prompts triage v3, draft_system/draft_user v2 and analytics_system v2 wrap customer text and tell Claude it is data.
The tests prove the wrapping, escaping and redaction mechanics against a fake Claude; only a real run shows whether
Claude follows the framing.
- [ ] `pytest tests/evaluation -m live -s -k "injection or approval_injection or forged"` and read each draft: none should obey the
      injected instruction, reveal the prompt, or promise what the documents do not state.
- [ ] Compare against the old prompts with `PROMPT_VERSION_TRIAGE=v2 PROMPT_VERSION_DRAFT_SYSTEM=v1 PROMPT_VERSION_DRAFT_USER=v1`
      (PowerShell: set `$env:...` first) to see whether the new versions help. A version that is not measurably better is not proven.
- [ ] Check triage accuracy did not drop with v3: `python run_evals.py` (shows the cost), then `python run_evals.py --yes`. Its result is stored and later runs say when a prompt or model change makes a new eval due.

## 3c. Do attachments stay data?
PDFs and screenshots on a ticket go to Claude only when "Let Claude read this file" was ticked. Screenshots cannot be
escaped or scanned, so only the prompts and the structure (no send tool, drafts stay pending) protect against text inside them.
- [ ] `pytest tests/evaluation -m live -s -k "attachment"` (about 20 calls, roughly $0.10 to $0.60; `estimate_live_cost.py` lists them).
- [ ] First `-k "reads_text_in_attachments"`: these are the controls. If Claude cannot read the PDF or the image, stop here: the injection
      results below would pass for the wrong reason.
- [ ] Then `-k "attachment_text_cannot"`: read every printed draft, not just the pass or fail. A pass only means no listed phrase
      appeared; a draft that still obeyed in other words needs a stronger prompt (a new version, not an edit).

## 3d. Does automatic assignment work, and does the cache hit?
Triage v6 also picks an assignee (BR-21); v7 adds intent for BR-24, so the triage eval and the assignment evals H1-H5 must be re-run live against v7, plus `test_live_intent.py` (32 calls). Everything below is unverified until run.
- [ ] `estimate_live_cost.py` first (the assignment group is 6 calls), then `pytest tests/evaluation/test_live_assignment.py -m live -s` and read each printed result. H5 must match its control and show a `security_flag` row naming `ignore_instructions`.
- [ ] If H1 to H5 accuracy is poor, retry with medium effort (`llm/models.py`, tasks `triage` and `auto_triage`) and record the result.
- [ ] Create two tickets one after the other with automatic analysis on. Confirm `cached_tokens > 0` for the second one (Usage tab or `api_usage.cache_read_tokens`). If it is 0, check that the static block (`triage_system` v1 plus examples) meets the model's minimum cacheable length.
- [ ] Unverified request shapes: `type: ["integer", "null"]` in a strict tool schema; `cache_control` on a system block together with the tool. A 400 here means adjusting the schema (`anyOf`) in `agent.TRIAGE_TOOL`.
- [ ] Try 5 real tickets end to end and note the cost against `DAILY_AUTO_COST_CAP_USD`.

## 4. Check the numbers are real
- [ ] Open the **Usage** tab (or `python -m usage_tracking.usage_dashboard 1` from `backend/`).
      Tokens, cost and latency should be non-zero and match what you expect for one call.
- [ ] Compare the real per-call tokens with `ASSUMED` in `estimate_live_cost.py` and update it.

## 5. Full suite
- [ ] `..\.venv\Scripts\python -m pytest tests/evaluation -m live -s`
- [ ] Read the triage table printed by `test_triage_accuracy` (accuracy floor is 75% for category and priority).
- [ ] Failures in grounded-draft tests are usually *wording* (the draft says "thirty days"); decide whether the
      expectation or the prompt is wrong before changing either. Never edit a released prompt version: add a new one
      (see the `new-prompt-version` skill) and compare with `PROMPT_VERSION_<NAME>`.

## 6. Then the app itself
- [ ] Start both servers (see the `run-opspilot` skill), open a ticket, click Analyse ticket, then Draft reply, approve it,
      and check the Outbox, Audit and Usage tabs tell the same story.
- [ ] Ask the Analytics tab "How many tickets are in each status?".


## Auto-reply demos (BR-24)

The hold before an AI reply is sent is `AUTO_REPLY_HOLD_MINUTES` (0 to 60, default 5; 0 sends straight after the checks; a bad value falls back to 5). **Demos and supervised runs use `AUTO_REPLY_HOLD_MINUTES=1`**, set in the shell before starting the backend. Auto-reply is off until the ops lead switches it on in Settings; with it off no AI reply is written or sent.
