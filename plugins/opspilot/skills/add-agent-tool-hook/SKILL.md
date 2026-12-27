---
name: add-agent-tool-hook
description: Add a pre-tool or post-tool hook to the OpsPilot agent (backend/hooks) for guarding, modifying or logging the agent's tool calls. Not for Claude Code's own hooks in .claude/hooks.
---

# Add an agent tool hook

Every tool call made by the app's Claude agent goes through `backend/hooks/__init__.py` (`run_pre` / `run_post`).

1. Create a module:
   - Pre-tool: `backend/hooks/pre_tool/<name>.py` with `def hook(tool, tool_input) -> tool_input`. To deny a call, `from .. import HookBlocked` inside the function and `raise HookBlocked("reason")`. The reason is returned to Claude as an error result, so write it so Claude can adapt.
   - Post-tool: `backend/hooks/post_tool/<name>.py` with `def hook(tool, tool_input, result) -> result`.
2. Register it in `PRE_HOOKS` or `POST_HOOKS` in `backend/hooks/__init__.py`. Use `"*"` for every tool or the tool's name for one tool. Hooks run in listed order, `"*"` first. Add the import at the top.
3. Test it directly:
   ```
   cd backend
   ..\.venv\Scripts\python -c "from hooks import run_tool; print(run_tool('TOOL', {...}, lambda i: 'ok'))"
   ```
   Test both an allowed and a blocked input.

## Rules
- The agent must never get a tool that sends or approves a reply. `block_send_tools` enforces this. Do not weaken it.
- Post hooks that touch the database must never raise: catch and ignore failures, as `audit_tool_call` does.
- Hooks must not call Claude.
