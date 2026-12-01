"""Orders clippers runs (catalogue in `docs/notes/events.md` › Órdenes y trabajos)."""

from uuid import UUID

from app.shared.domain.events import JobOrder


class RefreshClipperProfile(JobOrder):
    """Recount one owner's profile: their clip was processed, edited or deleted, or a rule of one clip changed.

    ``user_id`` when the event knows the owner; otherwise ``clip_id``, and the owner is looked up from it.
    """

    job_type = "clippers.profile.refresh"
    module = "clippers"

    user_id: UUID | None = None
    clip_id: UUID | None = None


class RebuildClipperProfiles(JobOrder):
    """Recount every profile: an ACL rule of the instance, a category or a tag changed, or the nightly rebuild."""

    job_type = "clippers.profiles.rebuild"
    module = "clippers"


class MergeClipperProfiles(JobOrder):
    """Recount the account that stays after a merge, keep a star clip and drop the other profile (B-082)."""

    job_type = "clippers.user.merge"
    module = "clippers"

    survivor_id: UUID
    removed_id: UUID
