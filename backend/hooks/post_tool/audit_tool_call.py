"""Record every agent tool call in audit_log, tied to the ticket being worked on, with a short result note."""
import json
import re

from app import db
from hooks.context import current_ticket

_TITLE = re.compile(r'<document [^>]*title="([^"]*)"')


def outcome(tool, result) -> str | None:
    """A one-line description of what the tool did, for the ticket page. Never includes ticket or document text."""
    if tool == "search_docs" and isinstance(result, str):
        titles = _TITLE.findall(result)
        return f"{len(titles)} document(s) found: {', '.join(titles)}" if titles else "No matching documents"
    if tool == "draft_reply" and isinstance(result, dict) and "reply_id" in result:
        return "Saved as pending, waiting for a human"
    return None


def hook(tool, tool_input, result):
    try:
        db.audit("agent", f"tool:{tool}", json.dumps(tool_input)[:1000],
                 ticket_id=current_ticket.get(), outcome=outcome(tool, result))
    except Exception:
        pass  # auditing must never break the agent
    return result
