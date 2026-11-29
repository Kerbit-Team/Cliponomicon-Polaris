from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from app.shared.domain.actor import Actor, Role
from app.shared.domain.events import RecordsEvents
from app.modules.videos.domain.events import ClipCreated, ClipDeleted, ClipUpdated
from app.modules.catalog.domain.catalog import VideoCategory, VideoTag
from app.modules.media.domain.media import (
    VideoAspectRatio,
    VideoProcessingError,
    VideoProcessingStatus,
    VideoVariant,
)


@dataclass
class VideoOwner:
    id: UUID
    username: str
    display_name: str | None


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


@dataclass
class Video(RecordsEvents):
    id: UUID
    owner_id: UUID
    owner: VideoOwner | None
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
    variants: list[VideoVariant]
    latest_processing_error: VideoProcessingError | None
    favorite_count: int
    categories: list[VideoCategory]
    tags: list[VideoTag]
    created_at: datetime
    updated_at: datetime
    # Comments not deleted (B-071); computed by the query, not stored on the clip.
    comment_count: int = 0
    # A thumbnail change (B-074); the value of media's ThumbnailStatus, a plain string like processing filters.
    thumbnail_status: str = "ready"
    thumbnail_error: str | None = None
    thumbnail_request_id: UUID | None = None
    thumbnail_version: int = 0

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
