"""Pre/post tool hooks for the OpsPilot agent.

Pre-tool hooks: `hook(tool, tool_input) -> tool_input` (may modify input; raise HookBlocked to deny).
Post-tool hooks: `hook(tool, tool_input, result) -> result` (may modify result).

Register hooks in PRE_HOOKS / POST_HOOKS below. "*" hooks run for every tool,
then hooks registered for the specific tool name. Hooks run in listed order.
"""
from .post_tool import audit_tool_call, truncate_result
from .pre_tool import block_send_tools, block_unsafe_sql, validate_draft_reply, validate_get_ticket


class HookBlocked(Exception):
    """Raised by a pre-tool hook to deny a tool call. The message goes back to Claude."""


PRE_HOOKS = {
    "*": [block_send_tools.hook],
    "draft_reply": [validate_draft_reply.hook],
    "get_ticket": [validate_get_ticket.hook],
    "run_select": [block_unsafe_sql.hook],
}

POST_HOOKS = {
    "*": [audit_tool_call.hook, truncate_result.hook],
}


def _chain(table, tool):
    return table.get("*", []) + table.get(tool, [])


def run_pre(tool: str, tool_input: dict) -> dict:
    """Run pre-tool hooks; returns the (possibly modified) input or raises HookBlocked."""
    for h in _chain(PRE_HOOKS, tool):
        tool_input = h(tool, tool_input)
    return tool_input


def run_post(tool: str, tool_input: dict, result):
    for h in _chain(POST_HOOKS, tool):
        result = h(tool, tool_input, result)
    return result


def run_tool(tool: str, tool_input: dict, fn):
    """Run `fn(tool_input)` wrapped by pre/post hooks. Returns (result, is_error);
    a blocked call returns the block reason as an error result."""
    try:
        tool_input = run_pre(tool, tool_input)
    except HookBlocked as e:
        return f"Blocked by hook: {e}", True
    return run_post(tool, tool_input, fn(tool_input)), False
