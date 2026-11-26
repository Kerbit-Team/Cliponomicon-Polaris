"""Domain events and their CloudEvents envelope (step 1.5a, decisions 8, 9 and 12).

A domain event is a fact that already happened (``videos.clip.created``). Each
module declares its events as subclasses of ``DomainEvent`` and exports them
from its ``public.py``. Entities record them; the unit of work writes them to
the outbox in the same transaction as the change, and the relay publishes them.
"""

from datetime import UTC, datetime
from typing import Any, ClassVar
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

EVENTS_SUBJECT_PREFIX = "cliponomicon.events."


class DomainEvent(BaseModel):
    """Base of every event; the fields of a subclass are the event ``data``.

    Subclasses set ``event_type`` (``<module>.<entity>.<past verb>``), ``module``
    and, when a change breaks consumers, a higher ``data_version``.
    """

    model_config = ConfigDict(frozen=True)

    event_type: ClassVar[str]
    module: ClassVar[str]
    data_version: ClassVar[int] = 1

    @classmethod
    def subject(cls) -> str:
        return f"{EVENTS_SUBJECT_PREFIX}{cls.event_type}"


class Envelope(BaseModel):
    """CloudEvents 1.0 with the extensions ``dataversion``, ``correlationid``, ``causationid`` and ``actorid``."""

    model_config = ConfigDict(frozen=True)

    specversion: str = "1.0"
    id: str = Field(default_factory=lambda: str(uuid4()))
    source: str
    type: str
    time: datetime = Field(default_factory=lambda: datetime.now(UTC))
    datacontenttype: str = "application/json"
    dataversion: int
    correlationid: str
    causationid: str | None = None
    actorid: str | None = None
    data: dict[str, Any]

    @classmethod
    def wrap(
        cls,
        event: DomainEvent,
        *,
        correlation_id: str,
        causation_id: str | None = None,
        actor_id: str | None = None,
    ) -> "Envelope":
        return cls(
            source=f"cliponomicon/{event.module}",
            type=event.event_type,
            dataversion=event.data_version,
            correlationid=correlation_id,
            causationid=causation_id,
            actorid=actor_id,
            data=event.model_dump(mode="json"),
        )


class RecordsEvents:
    """Mixin for entities: they note what happened to them until the unit of work collects it.

    Why it exists:
        Decision 12: the entity knows the intention of a change, the repository
        does not. Events live in the instance (not in a dataclass field), so
        they are never compared, copied into ``replace()`` results or saved.
    """

    def record_event(self, event: DomainEvent) -> None:
        self.__dict__.setdefault("_domain_events", []).append(event)

    def pull_events(self) -> list[DomainEvent]:
        """Return the recorded events and forget them."""
        return self.__dict__.pop("_domain_events", [])
