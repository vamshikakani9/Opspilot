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
import re

import anthropic

from app.config import ANTHROPIC_API_KEY, CLAUDE_MAX_RETRIES, CLAUDE_TIMEOUT_S
from usage_tracking import atracked_create, record_batch_result, tracked_create, tracked_stream, usage_context

from . import models
from .errors import check_response


def _options() -> dict:
    # api_key=None lets the SDK fall back to a signed-in `ant auth login` profile (config removes placeholder keys)
    return {"api_key": ANTHROPIC_API_KEY or None, "timeout": CLAUDE_TIMEOUT_S, "max_retries": CLAUDE_MAX_RETRIES}


client = anthropic.Anthropic(**_options())
aclient = anthropic.AsyncAnthropic(**_options())


def create(task: str, max_retries: int | None = None, **request):
    """Messages call for `task`. `request` carries messages and, optionally, system and tools; `max_retries` overrides the SDK retry count for this call only."""
    sdk = client.with_options(max_retries=max_retries) if max_retries is not None and hasattr(client, "with_options") else client
    resp = tracked_create(sdk, task, **models.request_kwargs(task), **request)
    check_response(resp)
    return resp


async def acreate(task: str, **request):
    resp = await atracked_create(aclient, task, **models.request_kwargs(task), **request)
    check_response(resp)
    return resp


def stream(task: str, **request):
    """Opens a streamed Messages call for `task` as a context manager, logged through usage_tracking.
    Iterate its text_stream, then run check_response on get_final_message() after the block so a refusal is caught."""
    return tracked_stream(client, task, **models.request_kwargs(task), **request)


def submit_batch(task: str, requests: dict[str, dict]):
    """Sends many Messages requests as one Message Batches job (half price, results usually within an hour).
    `requests` maps a custom id to that request's messages/system/tools; the task's settings are applied to each."""
    items = [{"custom_id": cid, "params": {**models.request_kwargs(task), **req}} for cid, req in requests.items()]
    return client.messages.batches.create(requests=items)


def batch_status(batch_id: str):
    """Fetches a batch's processing status and request counts."""
    return client.messages.batches.retrieve(batch_id)


def _id_in(custom_id: str) -> int | None:
    """Reads the ticket number at the end of a batch request id (for example "ticket-12"), or None when there is none."""
    m = re.search(r"(\d+)$", custom_id or "")
    return int(m.group(1)) if m else None


def batch_results(batch_id: str, task: str):
    """Yields (custom_id, message, error) for each request of an ended batch and logs its usage at the batch price.
    Exactly one of message / error is set; check_response problems (refusal, cut off) are returned as the error."""
    model = models.settings(task).model
    for item in client.messages.batches.results(batch_id):
        result = item.result
        if result.type == "succeeded":
            try:
                check_response(result.message)
                error = None
            except Exception as e:  # noqa: BLE001
                error = getattr(e, "detail", str(e))
            with usage_context.bound(ticket_id=_id_in(item.custom_id)):
                record_batch_result(task, model, result.message, error)
            yield item.custom_id, (None if error else result.message), error
        else:
            reason = {"errored": "Claude returned an error for this request.",
                      "canceled": "The batch was canceled before this request ran.",
                      "expired": "The batch expired before this request ran."}.get(result.type, f"Request {result.type}.")
            with usage_context.bound(ticket_id=_id_in(item.custom_id)):
                record_batch_result(task, model, None, reason)
            yield item.custom_id, None, reason
