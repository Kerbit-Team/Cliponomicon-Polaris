from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from uuid import UUID

from app.modules.access.public import ClipFacts, ViewFilter
from app.modules.interactions.domain.interaction import VideoReaction
from app.modules.interactions.domain.comments import CommentPage, VideoComment
from app.modules.interactions.domain.merge import ReactionRow
from app.modules.interactions.domain.views import VideoView, ViewOrigin
from app.modules.videos.domain.ports import VideoListResult


class InteractionRepository(ABC):
    @abstractmethod
    def add_favorite(self, video_id: UUID, user_id: UUID) -> None:
        pass

    @abstractmethod
    def remove_favorite(self, video_id: UUID, user_id: UUID) -> None:
        pass

    @abstractmethod
    def list_favorites(
        self,
        *,
        user_id: UUID,
        access: ViewFilter | None,
        limit: int,
        offset: int,
    ) -> VideoListResult:
        """The user's favorites that ``access`` lets through (the ACL, B-068), newest first."""

    @abstractmethod
    def is_favorite(self, video_id: UUID, user_id: UUID) -> bool:
        pass

    @abstractmethod
    def set_reaction(
        self,
        video_id: UUID,
        user_id: UUID,
        reaction_type: str,
    ) -> VideoReaction:
        pass

    @abstractmethod
    def remove_reaction(self, video_id: UUID, user_id: UUID) -> None:
        pass

    @abstractmethod
    def count_user_reactions(self, video_id: UUID, user_id: UUID) -> int:
        pass

    @abstractmethod
    def has_user_reaction(
        self,
        video_id: UUID,
        user_id: UUID,
        reaction_type: str,
    ) -> bool:
        pass

    @abstractmethod
    def get_reaction_counts(self, video_id: UUID) -> dict[str, int]:
        pass


class ViewRepository(ABC):
    """Seen and not seen (B-070). Writes are upserts, so two requests at once both count. It never commits."""

    @abstractmethod
    def record_view(self, video_id: UUID, user_id: UUID, at: datetime, origin: ViewOrigin, device: str | None) -> None:
        """Add one view: create the row, or count one more and mark it seen again."""

    @abstractmethod
    def mark_seen(self, video_ids: list[UUID], user_id: UUID, at: datetime) -> None:
        """Mark by hand: no view is counted, ``seen_at`` is kept if it was already seen."""

    @abstractmethod
    def unmark(self, video_id: UUID, user_id: UUID) -> None:
        """``seen`` goes false; the row, its dates and its count stay."""

    @abstractmethod
    def get(self, video_id: UUID, user_id: UUID) -> VideoView | None:
        pass

    @abstractmethod
    def seen_at_by_video(self, user_id: UUID, video_ids: list[UUID]) -> dict[UUID, datetime | None]:
        """The clips of ``video_ids`` the user has as seen, with their ``seen_at``."""

    @abstractmethod
    def visible_clip_ids(self, access: ViewFilter, video_ids: list[UUID] | None) -> list[UUID]:
        """The clips ``access`` lets through: all of them, or those of ``video_ids``."""


class ClipLookup(ABC):
    """The ACL facts of a clip, from ``videos`` (wired in ``wiring.py``), so views need no import of it."""

    @abstractmethod
    def facts(self, video_id: UUID) -> ClipFacts | None:
        pass


class CommentRepository(ABC):
    """Comments on a clip (B-071). It never commits."""

    @abstractmethod
    def add(self, comment: VideoComment) -> VideoComment:
        pass

    @abstractmethod
    def get(self, comment_id: UUID) -> VideoComment | None:
        pass

    @abstractmethod
    def save(self, comment: VideoComment) -> None:
        """Write the text, ``edited_at`` and the deletion of an existing comment."""

    @abstractmethod
    def of_clip(self, video_id: UUID, limit: int, offset: int) -> CommentPage:
        """Oldest first, deleted ones included, so the conversation keeps its place."""

    @abstractmethod
    def counts(self, video_ids: list[UUID]) -> dict[UUID, int]:
        """Comments not deleted, per clip; a clip without any is left out."""

    @abstractmethod
    def all_with_titles(self) -> list[tuple[VideoComment, str]]:
        """Every comment with its clip's title, newest first, for the backoffice."""


class AuthorNames(ABC):
    """Usernames of comment authors, from ``accounts`` (wired in ``wiring.py``)."""

    @abstractmethod
    def usernames(self, user_ids: list[UUID]) -> dict[UUID, str]:
        pass


class InteractionMergeStore(ABC):
    """Reads and rewrites the interactions of one user, for an account merge (B-082).

    The use case decides what the survivor keeps (``domain/merge.py``); this only moves rows.
    """

    @abstractmethod
    def favorites(self, user_id: UUID) -> dict[UUID, datetime]:
        """Clip -> when the user marked it."""

    @abstractmethod
    def reactions(self, user_id: UUID) -> dict[UUID, list[ReactionRow]]:
        """Clip -> the user's reactions on it."""

    @abstractmethod
    def views(self, user_id: UUID) -> dict[UUID, VideoView]:
        """Clip -> the user's view of it."""

    @abstractmethod
    def drop_user_rows(self, user_id: UUID) -> None:
        """Delete the user's favorites (lowering each clip's favourite count), reactions and views."""

    @abstractmethod
    def put_favorite(self, user_id: UUID, video_id: UUID, created_at: datetime) -> None:
        """Add the favorite, raising the clip's count, or change the date of the one there is."""

    @abstractmethod
    def put_reactions(self, user_id: UUID, video_id: UUID, rows: list[ReactionRow]) -> None:
        """Make ``rows`` the user's only reactions on the clip."""

    @abstractmethod
    def put_view(self, view: VideoView) -> None:
        """Write the view of ``view.user_id`` on its clip, replacing the one there is."""

    @abstractmethod
    def reassign_comments(self, from_user_id: UUID, to_user_id: UUID) -> int:
        """Author and «deleted by» of the comments; returns how many comments changed."""

