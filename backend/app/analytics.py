"""Manager analytics chat: Claude calls the custom MCP server's tools over stdio."""
import sys
from contextlib import AsyncExitStack

import anthropic
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from hooks import HookBlocked, run_post, run_pre
from usage_tracking import atracked_create

from .ai_errors import AIError, check_response
from .config import ANTHROPIC_API_KEY, CLAUDE_MAX_RETRIES, CLAUDE_TIMEOUT_S, MCP_SERVER_PATH, MODEL
from .prompts import render

aclient = anthropic.AsyncAnthropic(api_key=ANTHROPIC_API_KEY or None, timeout=CLAUDE_TIMEOUT_S,
                                   max_retries=CLAUDE_MAX_RETRIES)


async def ask(question: str, max_turns: int = 8) -> str:
    try:
        return await _ask(question, max_turns)
    except BaseExceptionGroup as eg:
        # The MCP client runs in an anyio task group, which wraps any error raised inside it.
        # Unwrap so callers see the real exception (e.g. a Claude rate limit) and can handle it.
        err = eg
        while isinstance(err, BaseExceptionGroup) and len(err.exceptions) == 1:
            err = err.exceptions[0]
        if isinstance(err, BaseExceptionGroup):
            raise
        raise err from None


async def _ask(question: str, max_turns: int) -> str:
    params = StdioServerParameters(command=sys.executable, args=[MCP_SERVER_PATH])
    async with AsyncExitStack() as stack:
        read, write = await stack.enter_async_context(stdio_client(params))
        session = await stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        tools = [{"name": t.name, "description": t.description or "", "input_schema": t.inputSchema}
                 for t in (await session.list_tools()).tools]
        messages = [{"role": "user", "content": question}]
        system, _ = render("analytics_system")
        for _ in range(max_turns):
            resp = await atracked_create(aclient, "analytics", model=MODEL, max_tokens=4000, system=system,
                                         tools=tools, messages=messages)
            check_response(resp)
            messages.append({"role": "assistant", "content": resp.content})
            calls = [b for b in resp.content if b.type == "tool_use"]
            if not calls:
                return "".join(b.text for b in resp.content if b.type == "text")
            results = []
            for c in calls:
                try:
                    tool_in = run_pre(c.name, c.input)
                except HookBlocked as e:
                    results.append({"type": "tool_result", "tool_use_id": c.id,
                                    "content": f"Blocked by hook: {e}", "is_error": True})
                    continue
                r = await session.call_tool(c.name, tool_in)
                text = run_post(c.name, tool_in, "".join(x.text for x in r.content if hasattr(x, "text")))
                results.append({"type": "tool_result", "tool_use_id": c.id, "content": text,
                                "is_error": bool(r.isError)})
            messages.append({"role": "user", "content": results})
    raise AIError("The analysis needed too many steps. Try a more specific question.", 502)
