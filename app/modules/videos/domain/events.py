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
    created_at: datetime


class ClipDeleted(DomainEvent):
    """A clip was deleted; whoever keeps something about it (files, favourites) can drop it."""

    event_type = "videos.clip.deleted"
    module = "videos"

    clip_id: UUID
    owner_id: UUID
    title: str


class ClipUpdated(DomainEvent):
    """A clip's metadata was edited (title, description, categories, tags): what counts it may recount (B-073)."""

    event_type = "videos.clip.updated"
    module = "videos"

    clip_id: UUID
    owner_id: UUID
