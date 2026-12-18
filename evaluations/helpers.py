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
