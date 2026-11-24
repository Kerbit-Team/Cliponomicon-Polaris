from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import BinaryIO
from uuid import UUID

from app.modules.videos.domain.video import (
    Video,
    VideoCreate,
    VideoProcessingResult,
    VideoVariantType,
)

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
    sort_by: str = VIDEO_LIST_DEFAULT_SORT_BY
    sort_direction: str = VIDEO_LIST_DEFAULT_SORT_DIRECTION


@dataclass(frozen=True)
class VideoListResult:
    items: list[Video]
    total: int


class VideoRepository(ABC):
    @abstractmethod
    def get_by_id(self, video_id: UUID) -> Video | None:
        pass

    @abstractmethod
    def list_visible(
        self,
        *,
        current_user_id: UUID | None,
        filters: VideoListFilters,
        limit: int,
        offset: int,
    ) -> VideoListResult:
        pass

    @abstractmethod
    def list_by_processing_status(
        self,
        statuses: list[str],
    ) -> list[Video]:
        pass

    @abstractmethod
    def create(self, video: VideoCreate) -> Video:
        pass

    @abstractmethod
    def mark_processing(self, video_id: UUID) -> Video | None:
        pass

    @abstractmethod
    def mark_processed(
        self,
        video_id: UUID,
        result: VideoProcessingResult,
    ) -> Video | None:
        pass

    @abstractmethod
    def mark_failed(
        self,
        video_id: UUID,
        *,
        error_type: str,
        error_message: str,
        job_id: str | None,
        duration_ms: float | None,
    ) -> Video | None:
        pass

    @abstractmethod
    def reset_processing(self, video_id: UUID) -> Video | None:
        pass

    @abstractmethod
    def update_metadata(
        self,
        video_id: UUID,
        *,
        title: str | None = None,
        description: str | None = None,
        is_registered_only: bool | None = None,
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











class VideoStorage(ABC):
    @abstractmethod
    def save_original(
        self,
        *,
        video_id: UUID,
        original_filename: str,
        content_type: str | None,
        file: BinaryIO,
    ) -> None:
        pass

    @abstractmethod
    def delete_original(self, video_id: UUID) -> None:
        pass

    @abstractmethod
    def delete_video_files(self, video_id: UUID) -> None:
        pass

    @abstractmethod
    def delete_processing_outputs(self, video_id: UUID) -> None:
        pass

    @abstractmethod
    def get_original_path(self, video_id: UUID) -> Path | None:
        pass

    @abstractmethod
    def get_variant_path(self, video_id: UUID, variant_type: VideoVariantType) -> Path | None:
        pass

    @abstractmethod
    def get_thumbnail_path(self, video_id: UUID) -> Path | None:
        pass


class VideoTranscoder(ABC):
    @abstractmethod
    def transcode(self, video_id: UUID) -> VideoProcessingResult:
        pass


class VideoProcessingQueue(ABC):
    @abstractmethod
    def enqueue(self, video_id: UUID, *, force: bool = False) -> None:
        pass
