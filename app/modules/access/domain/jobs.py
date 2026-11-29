"""Orders access runs (catalogue in `docs/notes/events.md` › Órdenes y trabajos)."""

from uuid import UUID

from app.shared.domain.events import JobOrder


class DeleteClipRules(JobOrder):
    """Forget the rules of a deleted clip; a step of the clip deletion flow."""

    job_type = "access.clip_rules.delete"
    module = "access"

    clip_id: UUID
