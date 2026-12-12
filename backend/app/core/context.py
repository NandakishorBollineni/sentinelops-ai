"""Per-request context that has to be readable from deep in the call stack.

A ContextVar keeps the correlation id available to the log formatter, the
exception handlers and the repositories without threading it through every
function signature. It is set by RequestContextMiddleware and reset on exit.
"""

from __future__ import annotations

from contextvars import ContextVar

_request_id: ContextVar[str | None] = ContextVar("sentinelops_request_id", default=None)


def set_request_id(request_id: str) -> None:
    _request_id.set(request_id)


def get_request_id() -> str | None:
    return _request_id.get()


def clear_request_id() -> None:
    _request_id.set(None)
