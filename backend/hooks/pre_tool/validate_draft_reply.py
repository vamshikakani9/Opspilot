"""Reject empty or oversized drafts before they are saved."""
MAX_LEN = 4000


def hook(tool, tool_input):
    from .. import HookBlocked
    draft = (tool_input.get("draft") or "").strip()
    if not draft:
        raise HookBlocked("draft is empty")
    if len(draft) > MAX_LEN:
        raise HookBlocked(f"draft is {len(draft)} chars; keep it under {MAX_LEN}")
    return {**tool_input, "draft": draft}
