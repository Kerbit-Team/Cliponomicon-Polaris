from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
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
    # Seen or not seen by ``seen_by`` (B-070); both or neither.
    seen_by: UUID | None = None
    seen: bool | None = None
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


class CatalogReferences(ABC):
    """The categories and tags of catalog, as videos sees them when a clip names some (B-004, B-106)."""

    @abstractmethod
    def unknown(self, category_ids: list[UUID], tag_ids: list[UUID]) -> tuple[list[UUID], list[UUID]]:
        """The category ids and the tag ids that do not exist, each in the order given and without repeats."""
