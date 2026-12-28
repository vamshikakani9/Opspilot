"""Remembers which ticket or live chat an AI call is being made for, so the usage log can say what each ticket cost.

Callers wrap the work in `bound(...)` (or decorate the entry function with `for_ticket`); usage_logger reads `current()` when it
records a call. It changes nothing about the call itself: no argument, header or prompt is touched."""
import functools
import inspect
from contextlib import contextmanager
from contextvars import ContextVar

_current: ContextVar[tuple[int | None, int | None]] = ContextVar("usage_context", default=(None, None))


def current() -> tuple[int | None, int | None]:
    """Returns (ticket id, chat session id) for the call being recorded; either is None when unknown."""
    return _current.get()


@contextmanager
def bound(ticket_id: int | None = None, chat_session_id: int | None = None):
    """Marks every AI call made inside the block as belonging to this ticket and/or chat; an inner block keeps an outer value it does not set."""
    outer_ticket, outer_chat = _current.get()
    token = _current.set((ticket_id if ticket_id is not None else outer_ticket, chat_session_id if chat_session_id is not None else outer_chat))
    try:
        yield
    finally:
        _current.reset(token)


def for_ticket(arg: str):
    """Decorates a function so every AI call inside it is attributed to the ticket id passed as the argument called `arg`."""
    def wrap(fn):
        sig = inspect.signature(fn)

        @functools.wraps(fn)
        def inner(*args, **kwargs):
            tid = sig.bind(*args, **kwargs).arguments.get(arg)
            with bound(ticket_id=tid if isinstance(tid, int) else None):
                return fn(*args, **kwargs)
        return inner
    return wrap
