"""Orders videos runs (catalogue in `docs/notes/events.md` › Órdenes y trabajos)."""

from uuid import UUID

from app.shared.domain.events import JobOrder


class ReassignClips(JobOrder):
    """Give the clips of a merged-away account to the account that stays (B-082, a step of the merge flow)."""

    job_type = "videos.clips.reassign"
    module = "videos"

    survivor_id: UUID
    removed_id: UUID
