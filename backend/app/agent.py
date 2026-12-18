"""Claude-powered support agent: triage, doc-grounded answers, reply drafting.

Safety property: the agent has NO tool that sends a reply. `draft_reply` only
stores a row with status='pending'; a human must approve it via the API.
"""
import json

import anthropic

from hooks import run_tool
from usage_tracking import tracked_create

from . import db, search
from .ai_errors import AIError, check_response
from .config import ANTHROPIC_API_KEY, CLAUDE_MAX_RETRIES, CLAUDE_TIMEOUT_S, MODEL
from .prompts import render

client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY or None, timeout=CLAUDE_TIMEOUT_S,
                             max_retries=CLAUDE_MAX_RETRIES)

TRIAGE_TOOL = {
    "name": "record_triage",
    "description": "Record the triage classification of a support ticket.",
    "strict": True,
    "input_schema": {
        "additionalProperties": False,
        "type": "object",
        "properties": {
            "category": {"type": "string", "enum": ["billing", "account", "shipping", "technical", "other"]},
            "priority": {"type": "string", "enum": ["low", "medium", "high", "urgent"]},
            "sentiment": {"type": "string", "enum": ["positive", "neutral", "negative"]},
        },
        "required": ["category", "priority", "sentiment"],
    },
}

AGENT_TOOLS = [
    {
        "name": "search_docs",
        "description": "Search company documents for policy/how-to information. Returns matching docs.",
        "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
    },
    {
        "name": "draft_reply",
        "description": "Save the final draft reply for human review. Call exactly once when done.",
        "input_schema": {
            "type": "object",
            "properties": {
                "draft": {"type": "string"},
                "source_doc_ids": {"type": "array", "items": {"type": "integer"}},
            },
            "required": ["draft"],
        },
    },
]


def triage(ticket_id: int) -> dict:
    t = db.query("SELECT subject, body FROM tickets WHERE id=?", (ticket_id,))[0]
    prompt, pv = render("triage", subject=t["subject"], body=t["body"])
    # No forced tool_choice: Claude Sonnet 5.5 / Opus 5.5 return a 400 for it. The v2 prompt names the
    # tool and `strict` keeps the arguments schema-valid. max_tokens leaves room for adaptive thinking.
    resp = tracked_create(
        client, "triage", model=MODEL, max_tokens=2000, tools=[TRIAGE_TOOL],
        output_config={"effort": "low"},
        messages=[{"role": "user", "content": prompt}],
    )
    check_response(resp)
    result = next((b.input for b in resp.content if b.type == "tool_use" and b.name == "record_triage"), None)
    props = TRIAGE_TOOL["input_schema"]["properties"]
    if not result or any(result.get(k) not in props[k]["enum"] for k in props):
        raise AIError("Claude did not return a valid classification. Try again.", 502)
    db.execute("UPDATE tickets SET category=?, priority=?, sentiment=?, status='triaged' WHERE id=?",
               (result["category"], result["priority"], result["sentiment"], ticket_id))
    db.audit("agent", "triage", json.dumps({"ticket_id": ticket_id, "prompt_version": pv, **result}))
    return result


def search_docs(query: str) -> list[dict]:
    return search.search(query)


def _dispatch(name: str, i: dict, ticket_id: int, sv: str, uv: str):
    if name == "search_docs":
        return json.dumps(search_docs(i["query"]))
    if name == "draft_reply":
        rid = db.execute("INSERT replies (ticket_id, draft, sources) VALUES (?,?,?)",
                         (ticket_id, i["draft"], json.dumps(i.get("source_doc_ids", []))))
        db.execute("UPDATE tickets SET status='drafted' WHERE id=?", (ticket_id,))
        db.audit("agent", "draft_reply", f"ticket={ticket_id} reply={rid} prompts=draft_system:{sv},draft_user:{uv}")
        return {"reply_id": rid}
    raise ValueError(f"unknown tool {name}")


def draft(ticket_id: int, max_turns: int = 6) -> int:
    """Run the tool-using agent; returns the id of the pending reply."""
    t = db.query("SELECT customer_email, subject, body FROM tickets WHERE id=?", (ticket_id,))[0]
    user_prompt, uv = render("draft_user", **t)
    system, sv = render("draft_system")
    messages = [{"role": "user", "content": user_prompt}]
    for _ in range(max_turns):
        resp = tracked_create(client, "draft", model=MODEL, max_tokens=4000, system=system,
                              tools=AGENT_TOOLS, messages=messages)
        check_response(resp)
        messages.append({"role": "assistant", "content": resp.content})
        calls = [b for b in resp.content if b.type == "tool_use"]
        if not calls:
            break
        results = []
        for c in calls:
            out, is_err = run_tool(c.name, c.input, lambda i, name=c.name: _dispatch(name, i, ticket_id, sv, uv))
            if isinstance(out, dict) and "reply_id" in out:
                return out["reply_id"]
            results.append({"type": "tool_result", "tool_use_id": c.id,
                            "content": out if isinstance(out, str) else json.dumps(out), "is_error": is_err})
        messages.append({"role": "user", "content": results})
    raise AIError("The agent did not produce a draft. Try again.", 502)
