"""Defense in depth for analytics SQL (the MCP server validates too)."""
import re

WRITE = re.compile(r"\b(insert|update|delete|drop|alter|create|truncate|merge|exec|execute|into)\b", re.I)


def hook(tool, tool_input):
    from .. import HookBlocked
    sql = (tool_input.get("sql") or "").strip().rstrip(";")
    if ";" in sql or not re.match(r"(?is)^(select|with)\b", sql) or WRITE.search(sql):
        raise HookBlocked("only a single read-only SELECT is allowed")
    return tool_input
