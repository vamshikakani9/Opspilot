"""The one place OpsPilot talks to the Claude Messages API.

    resp = client.create("triage", tools=[...], messages=[...])          # sync
    resp = await client.acreate("analytics", system=..., tools=..., messages=[...])

For a named task (see models.TASKS) this applies that task's model, max_tokens and effort, makes the call through
usage_tracking (tokens, cost, latency and errors are logged whether it succeeds or not), and then checks
stop_reason: a refusal or output cut off by max_tokens raises AIError instead of being returned as an answer.

SDK exceptions are logged and then re-raised unchanged; the API layer maps them with errors.translate. Retries
are the SDK's job (timeout and retry count come from config), so there is no retry loop here.

`client` and `aclient` are module attributes on purpose: tests replace them with scripted fakes.
"""
import anthropic

from app.config import ANTHROPIC_API_KEY, CLAUDE_MAX_RETRIES, CLAUDE_TIMEOUT_S
from usage_tracking import atracked_create, tracked_create

from . import models
from .errors import check_response


def _options() -> dict:
    # api_key=None lets the SDK fall back to a signed-in `ant auth login` profile (config removes placeholder keys)
    return {"api_key": ANTHROPIC_API_KEY or None, "timeout": CLAUDE_TIMEOUT_S, "max_retries": CLAUDE_MAX_RETRIES}


client = anthropic.Anthropic(**_options())
aclient = anthropic.AsyncAnthropic(**_options())


def create(task: str, **request):
    """Messages call for `task`. `request` carries messages and, optionally, system and tools."""
    resp = tracked_create(client, task, **models.request_kwargs(task), **request)
    check_response(resp)
    return resp


async def acreate(task: str, **request):
    resp = await atracked_create(aclient, task, **models.request_kwargs(task), **request)
    check_response(resp)
    return resp
