"""Which ticket the agent is working on, so tool hooks can attach their audit rows to it."""
from contextvars import ContextVar

current_ticket: ContextVar[int | None] = ContextVar("current_ticket", default=None)
