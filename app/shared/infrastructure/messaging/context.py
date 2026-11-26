"""Where the correlation, causation and actor of new messages come from (decision 14)."""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import uuid4

from app.shared.infrastructure.logging import request_id_context

# Set while a consumer handles a message: what it emits continues that chain.
correlation_id_context: ContextVar[str | None] = ContextVar("correlation_id", default=None)
causation_id_context: ContextVar[str | None] = ContextVar("causation_id", default=None)


class _ActorSlot:
    def __init__(self) -> None:
        self.actor_id: str | None = None


# Opened once per HTTP request. It is a shared object, not a plain value: FastAPI
# runs sync dependencies in other threads with a copy of the context, so a value
# set there would not reach the route, but a change to this object does.
_actor_slot_context: ContextVar[_ActorSlot | None] = ContextVar("actor_slot", default=None)


def open_actor_slot():
    """Start a request with no known actor; returns the token for ``close_actor_slot``."""
    return _actor_slot_context.set(_ActorSlot())


def close_actor_slot(token) -> None:
    _actor_slot_context.reset(token)


def remember_actor(actor_id: str) -> None:
    """Who is acting: messages created from now on in this request carry it as ``actorid``.

    Outside a request (a command, the worker) there is no slot and nothing is noted.
    """
    slot = _actor_slot_context.get()
    if slot is not None:
        slot.actor_id = actor_id


def current_correlation_id() -> str:
    """The chain a new message belongs to.

    Why it exists:
        A message handled by a consumer continues its chain; an HTTP request
        starts one with its ``request_id``; anything else (a command, a test)
        starts a new one.
    """
    correlation_id = correlation_id_context.get()
    if correlation_id:
        return correlation_id
    request_id = request_id_context.get()
    return request_id if request_id and request_id != "-" else str(uuid4())


def current_causation_id() -> str | None:
    return causation_id_context.get()


def current_actor_id() -> str | None:
    slot = _actor_slot_context.get()
    return slot.actor_id if slot is not None else None


@contextmanager
def handling_message(correlation_id: str, message_id: str) -> Iterator[None]:
    """While a consumer handles a message, what it emits keeps the correlation and points to it as cause."""
    correlation_token = correlation_id_context.set(correlation_id)
    causation_token = causation_id_context.set(message_id)
    try:
        yield
    finally:
        correlation_id_context.reset(correlation_token)
        causation_id_context.reset(causation_token)
