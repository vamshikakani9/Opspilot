"""Enforce the human-approval invariant: the agent may never call a send/approve tool."""
FORBIDDEN = ("send", "approve", "publish")


def hook(tool, tool_input):
    from .. import HookBlocked
    if any(w in tool.lower() for w in FORBIDDEN):
        raise HookBlocked(f"tool '{tool}' is not allowed: replies must be approved by a human")
    return tool_input
