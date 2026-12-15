from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from uuid import UUID

from app.modules.access.public import ViewFilter
from app.modules.videos.domain.video import Video, VideoCreate

VIDEO_LIST_DEFAULT_SORT_BY = "created_at"
VIDEO_LIST_DEFAULT_SORT_DIRECTION = "desc"
VIDEO_LIST_SORT_DIRECTIONS = ("asc", "desc")
VIDEO_LIST_SORT_FIELDS = (
    "created_at",
    "source_created_at",
    "updated_at",
    "title",
    "favorite_count",
    "duration_seconds",
)


@dataclass(frozen=True)
class VideoListFilters:
    title: str | None = None
    category_ids: list[UUID] | None = None
    tag_ids: list[UUID] | None = None
    owner_id: UUID | None = None
    created_from: date | None = None
    created_to: date | None = None
    edited: bool | None = None
    # The value of media's VideoProcessingStatus ("pending", "ready"…); a plain string keeps domain free of media.
    processing_status: str | None = None
    # Who may see what (B-068); None lists every clip, as for code that is not answering a person.
    access: ViewFilter | None = None
    # Only these clips, or all but these, for what another module knows of them (seen or not, B-070).
    only_ids: frozenset[UUID] | None = None
    except_ids: frozenset[UUID] | None = None
    sort_by: str = VIDEO_LIST_DEFAULT_SORT_BY
    sort_direction: str = VIDEO_LIST_DEFAULT_SORT_DIRECTION


@dataclass(frozen=True)
class VideoListResult:
    items: list[Video]
    total: int


@dataclass(frozen=True)
class ReadyClip:
    """A ready clip as other modules count it (clippers, B-073): who owns it, when it came and its categories."""

    id: UUID
    owner_id: UUID
    created_at: datetime
    category_ids: frozenset[UUID]


class VideoRepository(ABC):
    @abstractmethod
    def get_by_id(self, video_id: UUID) -> Video | None:
        pass

    @abstractmethod
    def list_visible(
        self,
        *,
        filters: VideoListFilters,
        limit: int,
        offset: int,
    ) -> VideoListResult:
        pass

    @abstractmethod
    def create(self, video: VideoCreate) -> Video:
        pass

    @abstractmethod
    def update_metadata(
        self,
        video_id: UUID,
        *,
        title: str | None = None,
        description: str | None = None,
        edited: bool | None = None,
        category_ids: list[UUID] | None = None,
        tag_ids: list[UUID] | None = None,
        source_created_at: datetime | None = None,
        source_created_at_set: bool = False,
    ) -> Video | None:
        pass

    @abstractmethod
    def delete(self, video_id: UUID) -> bool:
        pass

    @abstractmethod
    def reassign_owner(self, from_owner_id: UUID, to_owner_id: UUID) -> int:
        """Give every clip of ``from_owner_id`` to ``to_owner_id`` (account merge, B-082); returns how many."""

    @abstractmethod
    def ready_clips(self, access: ViewFilter, owner_id: UUID | None = None) -> list[ReadyClip]:
        """Ready clips that ``access`` admits, of one owner or of all, without loading the whole clips."""

    @abstractmethod
    def existing_ids(self, video_ids: set[UUID]) -> set[UUID]:
        """Which of these clips still exist."""

    @abstractmethod
    def visible_ids(self, access: ViewFilter, video_ids: Iterable[UUID] | None = None) -> list[UUID]:
        """The clips ``access`` lets through: all of them, or those of ``video_ids``."""

    @abstractmethod
    def titles(self, video_ids: Iterable[UUID]) -> dict[UUID, str]:
        """The title of each of these clips that exists."""

    @abstractmethod
    def lock(self, video_ids: Iterable[UUID]) -> None:
        """Keep these rows locked until the transaction ends, taken always in the same order."""

    @abstractmethod
    def change_favorite_counts(self, video_ids: Iterable[UUID], by: int) -> None:
        """Add ``by`` to each clip's ``favorite_count`` in the database; never below zero."""


@dataclass(frozen=True)
class ClipInteractions:
    """What people did with some clips, for one viewer. A clip without any is left out of each field."""

    favorite_ids: set[UUID] = field(default_factory=set)
    reaction_counts: dict[UUID, dict[str, int]] = field(default_factory=dict)
    comment_counts: dict[UUID, int] = field(default_factory=dict)
    # The clips the viewer has as seen and since when; ``None`` for an anonymous visitor.
    seen_at: dict[UUID, datetime | None] | None = None


class InteractionsOfClips(ABC):
    """What ``videos`` shows of the interactions of its clips (wired in ``wiring.py``), so it needs no import of them.

    Why it exists:
        A page of clips asks for everything at once, instead of once per clip
        (B-100). It does not check the ACL: give it clips the viewer may see.
    """

    @abstractmethod
    def read(self, video_ids: list[UUID], viewer_id: UUID | None) -> ClipInteractions:
        """Of these clips, for this viewer (``None``: anonymous)."""

    @abstractmethod
    def seen_ids(self, viewer_id: UUID) -> set[UUID]:
        """Every clip the viewer has as seen."""

    @abstractmethod
    def favorite_ids(self, viewer_id: UUID) -> list[UUID]:
        """The viewer's favorites, the last one marked first."""


class CatalogReferences(ABC):
    """The categories and tags of catalog, as videos sees them when a clip names some (B-004, B-106)."""

    @abstractmethod
    def unknown(self, category_ids: list[UUID], tag_ids: list[UUID]) -> tuple[list[UUID], list[UUID]]:
        """The category ids and the tag ids that do not exist, each in the order given and without repeats."""
