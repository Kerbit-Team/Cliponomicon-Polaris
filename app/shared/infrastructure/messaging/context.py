"""Where the correlation, causation and actor of new messages come from (decision 14)."""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import uuid4

from app.shared.infrastructure.logging import current_request_user, request_id_context, set_user_id

# Set while a consumer handles a message: what it emits continues that chain.
correlation_id_context: ContextVar[str | None] = ContextVar("correlation_id", default=None)
causation_id_context: ContextVar[str | None] = ContextVar("causation_id", default=None)


def remember_actor(actor_id: str) -> None:
    """Who is acting in this request (backoffice screens): events carry it as ``actorid`` and logs as ``user_id``.

    Outside a request (a command, the worker) nothing is noted.
    """
    if current_request_user() is not None:
        set_user_id(actor_id)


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
    """The user of the current request; None outside one, or before anyone authenticated."""
    request_user = current_request_user()
    user_id = request_user.user_id if request_user is not None else None
    return user_id if user_id and user_id != "-" else None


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
