from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from uuid import UUID

from app.shared.domain.actor import Actor, Role
from app.shared.domain.events import RecordsEvents
from app.modules.videos.domain.events import ClipCreated, ClipDeleted, ClipUpdated


class VideoAspectRatio(str, Enum):
    RATIO_4_3 = "4:3"
    RATIO_16_9 = "16:9"
    RATIO_21_9 = "21:9"


# Where a clip is in its life: ``media`` moves it, but the clip is of ``videos`` (decision 4). A comment and not a
# docstring, which would show in the OpenAPI.
class VideoProcessingStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


@dataclass
class VideoCreate:
    owner_id: UUID
    title: str
    description: str
    original_filename: str
    id: UUID | None = None
    edited: bool = False
    source_created_at: datetime | None = None
    category_ids: list[UUID] = field(default_factory=list)
    tag_ids: list[UUID] = field(default_factory=list)
    storage_bytes: int | None = None


@dataclass
class Video(RecordsEvents):
    id: UUID
    owner_id: UUID  # of accounts, which has the name
    title: str
    description: str
    original_filename: str
    edited: bool
    edited_at: datetime | None
    processing_status: VideoProcessingStatus
    width: int | None
    height: int | None
    aspect_ratio: VideoAspectRatio | None
    duration_seconds: float | None
    source_created_at: datetime | None
    thumbnail_path: str | None
    favorite_count: int
    category_ids: list[UUID]  # of catalog, which has their names
    tag_ids: list[UUID]
    created_at: datetime
    updated_at: datetime
    # A thumbnail change (B-074); the value of media's ThumbnailStatus, a plain string like processing filters.
    thumbnail_status: str = "ready"
    thumbnail_error: str | None = None
    thumbnail_request_id: UUID | None = None
    thumbnail_version: int = 0
    storage_bytes: int | None = None  # what its files take on disk (B-077); None: not measured yet

    def announce_created(self) -> None:
        self.record_event(
            ClipCreated(
                clip_id=self.id,
                owner_id=self.owner_id,
                title=self.title,
                original_filename=self.original_filename,
                created_at=self.created_at,
            )
        )

    def announce_updated(self) -> None:
        self.record_event(ClipUpdated(clip_id=self.id, owner_id=self.owner_id))

    def announce_deleted(self) -> None:
        self.record_event(ClipDeleted(clip_id=self.id, owner_id=self.owner_id, title=self.title))


def can_edit_video(video: Video, current_user: Actor | None) -> bool:
    if current_user is None:
        return False

    return current_user.id == video.owner_id or current_user.role in {
        Role.ADMIN,
        Role.SUPER_ADMIN,
    }


def can_delete_video(video: Video, current_user: Actor | None) -> bool:
    if current_user is None:
        return False

    return current_user.id == video.owner_id or current_user.role == Role.SUPER_ADMIN


def video_popularity_score(video: Video) -> int:
    total_favorites = video.favorite_count
    return video.favorite_count * 3 + total_favorites
