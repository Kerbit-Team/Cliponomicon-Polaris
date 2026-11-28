"""Events media writes (catalogue in `docs/notes/events.md`)."""

from uuid import UUID

from app.shared.domain.events import DomainEvent


class ProcessingRequested(DomainEvent):
    """Someone asked to process a failed clip again; it starts the same flow as an upload."""

    event_type = "media.processing.requested"
    module = "media"

    clip_id: UUID
