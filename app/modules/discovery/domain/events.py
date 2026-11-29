"""Events discovery emits (catalogue in `docs/notes/events.md`)."""

from datetime import date
from uuid import UUID

from app.shared.domain.events import DomainEvent


class CarouselSelected(DomainEvent):
    """The daily task chose the carousel of ``day`` (B-078); a recompute during the day does not emit it."""

    event_type = "discovery.carousel.selected"
    module = "discovery"

    day: date
    clip_ids: list[UUID]
