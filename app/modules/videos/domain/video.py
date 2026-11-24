from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from app.shared.domain.actor import Actor, Role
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
    is_registered_only: bool = False
    edited: bool = False
    source_created_at: datetime | None = None
    category_ids: list[UUID] = field(default_factory=list)
    tag_ids: list[UUID] = field(default_factory=list)


@dataclass
class Video:
    id: UUID
    owner_id: UUID
    owner: VideoOwner | None
    title: str
    description: str
    original_filename: str
    is_registered_only: bool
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


def can_view_video(video: Video, current_user: Actor | None) -> bool:
    if not video.is_registered_only:
        return True

    return current_user is not None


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


def can_favorite_or_react_to_video(video: Video, current_user: Actor | None) -> bool:
    return current_user is not None and can_view_video(video, current_user)


def video_popularity_score(video: Video) -> int:
    total_favorites = video.favorite_count
    return video.favorite_count * 3 + total_favorites
