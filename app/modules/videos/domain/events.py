"""Events the videos module emits (catalogue in `docs/notes/events.md`)."""

from datetime import datetime
from uuid import UUID

from app.shared.domain.events import DomainEvent


class ClipCreated(DomainEvent):
    """A clip was uploaded; its original file is stored and waits to be processed."""

    event_type = "videos.clip.created"
    module = "videos"

    clip_id: UUID
    owner_id: UUID
    title: str
    original_filename: str
    is_registered_only: bool
    created_at: datetime


class ClipDeleted(DomainEvent):
    """A clip was deleted; whoever keeps something about it (files, favourites) can drop it."""

    event_type = "videos.clip.deleted"
    module = "videos"

    clip_id: UUID
    owner_id: UUID
    title: str
