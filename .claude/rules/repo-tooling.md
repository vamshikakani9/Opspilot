---
paths:
  - ".claude/**"
  - "plugins/**"
  - ".claude-plugin/**"
---

# Tooling for this repo (Claude Code hooks, plugin, rules, skills)

- **Claude Code hooks** (for the assistant editing the repo, not the app): `.claude/hooks/`, wired in `.claude/settings.json`. They block edits to `.env` and released prompt versions, block destructive shell commands, syntax-check edited `.py` files.
  - **Key protection:** the PreToolUse hook (matcher `Edit|Write|MultiEdit|Bash|PowerShell|Read|Grep`) refuses to read, search, copy or edit `.env` / `.env.*` (`.env.example`, `.sample`, `.template` are allowed) and refuses commands that print the environment or the key (`printenv`, `$env:ANTHROPIC_...`, `os.environ` dumps, `echo $ANTHROPIC_API_KEY`). `settings.json` also denies `Read(./.env)`. Check the key with `config.HAS_API_KEY`, never by printing it. A guardrail, not a sandbox: code run through the app still holds the key in its own process.
  - Tests: `evaluations/tests/unit/test_claude_code_hook.py`. After editing the hook run `python plugins/sync_plugin.py`.
- **Plugin for teammates:** `plugins/opspilot/` packages the skills, commands (`/opspilot:check`, `health`, `safety-audit`) and Claude Code hooks; `.claude-plugin/marketplace.json` makes the repo a marketplace (`/plugin marketplace add <repo>`, `/plugin install opspilot@opspilot-tools`).
  - `.claude/skills` and `.claude/hooks/*.py` stay canonical: after changing them run `python plugins/sync_plugin.py` (a unit test fails when copies are stale); never edit the plugin copies.
  - Validate: `claude plugin validate plugins/opspilot` and `claude plugin validate .`. Inside this repo the plugin is redundant (see its README).
- **Scoped rules** (`.claude/rules/*.md`, `paths:` globs in frontmatter): keep `CLAUDE.md` to what is true everywhere and put area detail in the matching rule file; when a rule restates another place, change both.
- **Project skills:** `.claude/skills/<name>/SKILL.md`: `setup-database`, `run-opspilot`, `new-prompt-version`, `add-agent-tool-hook`, `usage-report`, `test-report`. Use them rather than improvising.
