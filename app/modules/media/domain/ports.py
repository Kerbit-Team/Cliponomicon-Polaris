from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import BinaryIO
from uuid import UUID

from app.modules.media.domain.media import VideoProcessingResult, VideoVariantType
from app.modules.videos.domain.video import Video


class MediaProcessingRepository(ABC):
    """Processing state of a clip: status, file metadata, variants and errors.

    Why it exists: the processing columns still live in the ``videos`` table
    (B-086, step 0.5), so this port writes them for ``media`` until the processing
    state moves to its own table with events.
    """

    @abstractmethod
    def get_by_id(self, video_id: UUID) -> Video | None:
        raise NotImplementedError

    @abstractmethod
    def list_by_processing_status(
        self,
        statuses: list[str],
    ) -> list[Video]:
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
        will_retry: bool = False,
    ) -> Video | None:
        """Record the failed attempt; the clip is «failed», or back to «pending» if another attempt will come."""

    @abstractmethod
    def reset_processing(self, video_id: UUID) -> Video | None:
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


class ClipReadyNotifier(ABC):
    """Tells an outside channel (Discord) that a clip is ready; it decides itself whether the clip qualifies."""

    @abstractmethod
    def notify_video_ready(self, video: Video):
        """Returns whether it was sent and, if not, why; raises if the channel failed (a temporary failure)."""
