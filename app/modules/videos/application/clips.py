"""What other modules may ask of the clips, without touching their tables (B-086)."""

from collections.abc import Iterable
from uuid import UUID

from app.modules.access.public import ClipFacts, ViewFilter
from app.modules.videos.application.access import clip_facts
from app.modules.videos.domain.ports import VideoRepository


class Clips:
    """The clips, for the modules that hang things on them (favorites, views, comments).

    Why it exists:
        ``favorite_count`` is a column of the clip because the listing sorts by
        it, but who marks favorites is ``interactions``. It asks for the change
        here, in its own transaction, so the count and the favorite are saved
        together (B-098). Nothing here commits.
    """

    def __init__(self, video_repository: VideoRepository) -> None:
        self.video_repository = video_repository

    def facts(self, video_id: UUID) -> ClipFacts | None:
        """What the ACL needs to know of the clip; ``None`` if there is no such clip."""
        video = self.video_repository.get_by_id(video_id)
        return clip_facts(video) if video is not None else None

    def visible_ids(self, access: ViewFilter, video_ids: Iterable[UUID] | None = None) -> list[UUID]:
        """The clips ``access`` lets through: all of them, or those of ``video_ids``."""
        return self.video_repository.visible_ids(access, video_ids)

    def titles(self, video_ids: Iterable[UUID]) -> dict[UUID, str]:
        return self.video_repository.titles(video_ids)

    def lock(self, video_ids: Iterable[UUID]) -> None:
        """Make other transactions that change these clips wait until this one ends.

        Call it before writing rows that point at the clips and then changing
        their count: MySQL shares a lock on the clip with every row that points
        at it, so two people marking the same clip at once would block each other.
        """
        self.video_repository.lock(video_ids)

    def change_favorite_counts(self, video_ids: Iterable[UUID], by: int) -> None:
        """Add ``by`` to the count of each clip, in the database, so no change is lost; never below zero."""
        self.video_repository.change_favorite_counts(video_ids, by)
