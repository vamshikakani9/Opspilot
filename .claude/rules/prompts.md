---
paths:
  - "backend/prompts/**"
  - "backend/app/prompts.py"
---

# Prompts

- Never edit a released prompt version. To change a prompt, add the next `vN.md` and switch `manifest.json` (or test it with `PROMPT_VERSION_<NAME>`). Use the `new-prompt-version` skill. A Claude Code hook already blocks edits to existing versions; do not work around it.
- Never put prompt text in Python. Prompts are rendered with `prompts.render(name, **vars)`, which returns the text and the version. Triage and draft audit rows record that version.
- Variables are `{{name}}`. A missing variable must raise, not render blank.
- Tool descriptions and schemas are not versioned and live in `backend/app/agent.py`; changing one changes behaviour just like a prompt does, so say so in the commit.
- Sonnet 5.5 rejects a forced `tool_choice`. Prompts that need a tool call must name the tool and say to call it (as triage `v2.md` does).
- A new prompt version is not proven until the live evals run against it (`evaluations/LIVE_RUN.md`). Say so rather than claiming it is better.

- Current versions (the source of truth is `backend/prompts/manifest.json`): `triage` v5, `draft_system` / `draft_user` v4, `analytics_system` v3, `ask_docs_system` / `ask_docs_user` v1.
