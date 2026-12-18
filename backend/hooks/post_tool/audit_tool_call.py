"""Record every agent tool call in audit_log."""
import json

from app import db


def hook(tool, tool_input, result):
    try:
        db.audit("agent", f"tool:{tool}", json.dumps(tool_input)[:1000])
    except Exception:
        pass  # auditing must never break the agent
    return result
