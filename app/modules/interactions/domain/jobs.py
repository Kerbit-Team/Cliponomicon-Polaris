"""Orders interactions runs (catalogue in `docs/notes/events.md` › Órdenes y trabajos)."""

from uuid import UUID

from app.shared.domain.events import JobOrder


class MergeUserInteractions(JobOrder):
    """Give the favourites, views, reactions and comments of a merged-away account to the one that stays (B-082)."""

    job_type = "interactions.user.merge"
    module = "interactions"

    survivor_id: UUID
    removed_id: UUID
