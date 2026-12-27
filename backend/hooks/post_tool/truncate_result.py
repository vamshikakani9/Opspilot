"""Cap tool output so a huge result cannot flood Claude's context."""
MAX_CHARS = 8000


def hook(tool, tool_input, result):
    if isinstance(result, str) and len(result) > MAX_CHARS:
        return result[:MAX_CHARS] + f"\n...[truncated {len(result) - MAX_CHARS} chars]"
    return result
