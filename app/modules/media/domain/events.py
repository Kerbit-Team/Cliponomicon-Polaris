"""Events media writes (catalogue in `docs/notes/events.md`)."""

from uuid import UUID

from app.shared.domain.events import DomainEvent


class ProcessingRequested(DomainEvent):
    """Someone asked to process a failed clip again; it starts the same flow as an upload."""

    event_type = "media.processing.requested"
    module = "media"

    clip_id: UUID


class ThumbnailChangeRequested(DomainEvent):
    """Someone asked for a new thumbnail; it starts the flow «cambio de miniatura» (B-074).

    ``upload`` is set for an uploaded image, ``at_seconds`` for a frame of the clip.
    """

    event_type = "media.thumbnail.requested"
    module = "media"

    clip_id: UUID
    request_id: UUID
    at_seconds: float | None = None
    upload: str | None = None


class ThumbnailUpdated(DomainEvent):
    """The new thumbnail of a clip is in place."""

    event_type = "media.thumbnail.updated"
    module = "media"

    clip_id: UUID
    request_id: UUID
    version: int


class ThumbnailFailed(DomainEvent):
    """A thumbnail change failed for good; the previous thumbnail stays."""

    event_type = "media.thumbnail.failed"
    module = "media"

    clip_id: UUID
    request_id: UUID
    error: str
