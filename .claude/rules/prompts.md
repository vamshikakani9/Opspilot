---
paths:
  - "backend/prompts/**"
  - "backend/app/prompts.py"
---

# Prompts

- Never edit a released version. Add the next `vN.md` and switch `manifest.json` (or try it with `PROMPT_VERSION_<NAME>`); skill `new-prompt-version`. A Claude Code hook blocks edits to released versions: don't work around it.
- Never put prompt text in Python: `prompts.render(name, **vars)` returns the text and the version; triage and draft audit rows record the version. Variables are `{{name}}`; a missing one must raise, not render blank.
- Tool descriptions and schemas are not versioned (they live in `backend/app/agent.py`); changing one changes behaviour like a prompt does, so say so in the commit.
- A prompt that needs a tool call names the tool and says to call it (as triage `v5.md` does).
- A new version is unproven until the live evals run against it (`evaluations/LIVE_RUN.md`): don't claim it is better.
- Current versions (source: `backend/prompts/manifest.json`): `triage` v9 (adds the `warranty_lookup` action intent; v8 added `action_intent` for BR-27; with `triage_system` v2, which adds intent, `is_english` and `injection_suspected` for BR-24; a new triage version means the triage, intent and action evals and assignment evals H1-H5 must be re-run live: the static, cached part), `draft_system` / `draft_user` v5, `analytics_system` v3, `ask_docs_system` / `ask_docs_user` v1, `auto_reply_system` v2 / `auto_reply_user` v1 (BR-24 grounded reply; unverified until the live step), `auto_reply_order_system` v1 (BR-27 order status reply, written only from the customer's own order facts; unverified until the live step), `chat_classify` v2 (live chat classifier; v2 names `warranty_lookup`), `assign_examples` v3 (v1 lacks the BR-24 intent fields, v2 the BR-27 `action_intent`; few-shot examples for assignment, rendered into `triage_system`; keep in step with `docs/assignment-scoring.md`).
