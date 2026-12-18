"""Shared test doubles: a scripted fake Anthropic client."""
from types import SimpleNamespace as NS


def tool_use(name, tool_input, id="tu_1"):
    return NS(type="tool_use", name=name, input=tool_input, id=id)


def text(t):
    return NS(type="text", text=t)


def message(*blocks, msg_id="msg_fake_1", stop_reason="tool_use", stop_details=None):
    usage = NS(input_tokens=100, output_tokens=50, cache_read_input_tokens=0, cache_creation_input_tokens=0)
    return NS(id=msg_id, content=list(blocks), usage=usage, stop_reason=stop_reason, stop_details=stop_details)


class RaisingClient:
    """Fake client whose every request raises `exc` (sync)."""

    def __init__(self, exc):
        self.exc = exc
        self.messages = self

    def create(self, **kwargs):
        raise self.exc


class AsyncFakeClient:
    """Async scripted client for the analytics chat; records every request."""

    def __init__(self, *scripted):
        self.scripted = list(scripted)
        self.calls = []
        self.messages = self

    async def create(self, **kwargs):
        self.calls.append({**kwargs, "messages": list(kwargs.get("messages", []))})
        if not self.scripted:
            raise AssertionError("AsyncFakeClient ran out of scripted responses")
        return self.scripted.pop(0)


class AsyncRaisingClient:
    """Async variant for the analytics chat."""

    def __init__(self, exc):
        self.exc = exc
        self.messages = self

    async def create(self, **kwargs):
        raise self.exc


class FakeStream:
    def __init__(self, final, fail=None):
        self.final, self.fail = final, fail

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get_final_message(self):
        return self.final


class FakeStreamClient:
    """Fake client exposing messages.stream(**kw) -> context manager."""

    def __init__(self, final):
        self.final = final
        self.messages = self

    def stream(self, **kwargs):
        return FakeStream(self.final)


class FakeAsyncStream(FakeStream):
    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get_final_message(self):
        return self.final


class FakeAsyncStreamClient(FakeStreamClient):
    def stream(self, **kwargs):
        return FakeAsyncStream(self.final)


class FakeClient:
    """Stands in for anthropic.Anthropic: returns scripted responses, records every request."""

    def __init__(self, *scripted):
        self.scripted = list(scripted)
        self.calls = []
        self.messages = self

    def create(self, **kwargs):
        # Snapshot the message list: the agent keeps appending to it after the call returns.
        self.calls.append({**kwargs, "messages": list(kwargs.get("messages", []))})
        if not self.scripted:
            raise AssertionError("FakeClient ran out of scripted responses")
        return self.scripted.pop(0)


class FakeBatchClient:
    """Scripted Message Batches client: batches.create/retrieve/results, as the Anthropic SDK exposes them.

    `outcomes` maps a custom id to a ready result: a message (success), or a string result type
    ("errored", "expired", "canceled"). Ids not listed succeed with `default`. `polls` is how many
    retrieve calls report 'in_progress' before the batch ends."""

    def __init__(self, default=None, outcomes=None, polls=0, create_error=None, retrieve_error=None):
        self.default, self.outcomes, self.polls = default, outcomes or {}, polls
        self.create_error, self.retrieve_error = create_error, retrieve_error
        self.created, self.retrievals = [], 0
        self.messages = self
        self.batches = self

    def create(self, requests):
        if self.create_error:
            raise self.create_error
        self.created.append(requests)
        return NS(id="msgbatch_fake", processing_status="in_progress")

    def retrieve(self, batch_id):
        self.retrievals += 1
        if self.retrieve_error:
            raise self.retrieve_error
        n = len(self.created[-1]) if self.created else 0
        if self.retrievals <= self.polls:
            return NS(id=batch_id, processing_status="in_progress",
                      request_counts=NS(succeeded=1, errored=0, canceled=0, expired=0, processing=n - 1))
        return NS(id=batch_id, processing_status="ended",
                  request_counts=NS(succeeded=n, errored=0, canceled=0, expired=0, processing=0))

    def results(self, batch_id):
        for req in self.created[-1]:
            out = self.outcomes.get(req["custom_id"], self.default)
            result = NS(type="succeeded", message=out) if not isinstance(out, str) else NS(type=out)
            yield NS(custom_id=req["custom_id"], result=result)


class FakeTextStream:
    """Streaming context manager that yields scripted text chunks and then a final message.

    If `exc` is given it is raised after `fail_after` chunks, as a dropped connection would."""

    def __init__(self, chunks, final, exc=None, fail_after=0):
        self.chunks, self.final, self.exc, self.fail_after = chunks, final, exc, fail_after

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    @property
    def text_stream(self):
        for i, chunk in enumerate(self.chunks):
            if self.exc and i == self.fail_after:
                raise self.exc
            yield chunk
        if self.exc and self.fail_after >= len(self.chunks):
            raise self.exc

    def get_final_message(self):
        return self.final


class FakeTextStreamClient:
    """Fake client whose messages.stream(**kw) returns a FakeTextStream and records the request in `calls`.

    `open_exc` is raised when the stream is opened (no credentials, rate limit)."""

    def __init__(self, chunks=(), final=None, exc=None, fail_after=0, open_exc=None):
        self.chunks = list(chunks)
        self.final = final or message(text("".join(self.chunks)), msg_id="msg_fake_ask", stop_reason="end_turn")
        self.exc, self.fail_after, self.open_exc = exc, fail_after, open_exc
        self.calls = []
        self.messages = self

    def stream(self, **kwargs):
        self.calls.append(kwargs)
        if self.open_exc:
            raise self.open_exc
        return FakeTextStream(self.chunks, self.final, self.exc, self.fail_after)
