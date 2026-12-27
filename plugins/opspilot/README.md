# OpsPilot plugin

Packages OpsPilot's Claude Code tooling so teammates get the same workflows and guardrails.

| Part | What it adds |
|---|---|
| **Skills** (`skills/`) | `setup-database`, `run-opspilot`, `new-prompt-version`, `add-agent-tool-hook`, `usage-report`, `test-report` |
| **Commands** (`commands/`) | `/opspilot:check` (lint + full tests + summary), `/opspilot:health` (is everything set up and running), `/opspilot:safety-audit` (read-only invariant check) |
| **Hooks** (`hooks/`) | Block edits to `.env`, block edits to released prompt versions, block destructive shell commands and printing `.env`, syntax-check edited `.py` files |

## Install

```
/plugin marketplace add <path-or-git-url-of-this-repo>
/plugin install opspilot@opspilot-tools
```

Skills and commands are then namespaced: `/opspilot:test-report`, `/opspilot:check`. Restart Claude Code to apply updates.

**Inside this repo you do not need it.** The repo's own `.claude/` folder already provides these skills and hooks to anyone who
opens it. Installing the plugin as well makes the skills appear twice and runs each hook twice (harmless, since they only
block or check, but redundant). Use the plugin where `.claude/` is not present, for example another checkout, a fork or a
teammate's separate working copy.

The skills and commands assume the working directory is an OpsPilot checkout (they refer to `db\migrate.py`,
`evaluations\run_report.py`, `backend\prompts` and so on).

## Maintaining it

- `.claude/skills/` and `.claude/hooks/*.py` are the source of truth. After changing them run
  `python plugins/sync_plugin.py`; a unit test fails if the plugin copies are stale.
- Never edit `skills/` or `hooks/*.py` in this folder directly. `commands/`, `hooks/hooks.json` and
  `.claude-plugin/plugin.json` are edited here by hand.
- Bump `version` in `.claude-plugin/plugin.json` when you change anything teammates should receive.
- Check it with `claude plugin validate plugins/opspilot` and `claude plugin validate .` (the marketplace).
