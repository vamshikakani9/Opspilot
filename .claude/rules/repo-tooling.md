---
paths:
  - ".claude/**"
  - "plugins/**"
  - ".claude-plugin/**"
---

# Tooling for this repo (Claude Code hooks, plugin, rules, skills)

- **Claude Code hooks** (for the assistant editing the repo, not the app): `.claude/hooks/`, wired in `.claude/settings.json`. They block edits to `.env` and released prompt versions, block destructive shell commands, syntax-check edited `.py` files.
- **Plugin for teammates:** `plugins/opspilot/` packages the skills, commands (`/opspilot:check`, `health`, `safety-audit`) and Claude Code hooks; `.claude-plugin/marketplace.json` makes the repo a marketplace (`/plugin marketplace add <repo>`, `/plugin install opspilot@opspilot-tools`).
  - `.claude/skills` and `.claude/hooks/*.py` stay canonical: after changing them run `python plugins/sync_plugin.py` (a unit test fails when copies are stale); never edit the plugin copies.
  - Validate: `claude plugin validate plugins/opspilot` and `claude plugin validate .`. Inside this repo the plugin is redundant (see its README).
- **Scoped rules:** `.claude/rules/*.md`, each with `paths:` globs in frontmatter, applying only to matching files. Keep `CLAUDE.md` to what is true everywhere; put area detail in the matching rule file (or add one), and when a rule restates another place, change both.
- **Project skills:** `.claude/skills/<name>/SKILL.md`: `setup-database`, `run-opspilot`, `new-prompt-version`, `add-agent-tool-hook`, `usage-report`, `test-report`. Use them rather than improvising.
