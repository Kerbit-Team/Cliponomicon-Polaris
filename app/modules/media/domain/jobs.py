"""Orders media runs (catalogue in `.agents/events.md` › Órdenes y trabajos)."""

from uuid import UUID

from app.shared.domain.events import JobOrder


class DeleteClipFiles(JobOrder):
    """Remove every file of a deleted clip: original, variants, thumbnail and leftovers of its processing."""

    job_type = "media.files.delete"
    module = "media"

    clip_id: UUID
