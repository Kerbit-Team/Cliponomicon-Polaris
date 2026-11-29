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

    @abstractmethod
    def request_thumbnail(self, video_id: UUID, request_id: UUID) -> None:
        """A thumbnail change is on its way: «pending», and ``request_id`` becomes the only one kept (B-074)."""

    @abstractmethod
    def finish_thumbnail(self, video_id: UUID, request_id: UUID, thumbnail_path: str) -> int | None:
        """«ready» with the new file and one version more, only if ``request_id`` is still the last; the version.

        The request is closed, so the same order run again finds nothing to do.
        """

    @abstractmethod
    def fail_thumbnail(self, video_id: UUID, request_id: UUID, error: str) -> bool:
        """«failed» with ``error``, only if ``request_id`` is still the last (and closes it); whether it was."""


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

    @abstractmethod
    def save_thumbnail_upload(self, video_id: UUID, request_id: UUID, file: BinaryIO, max_bytes: int) -> str:
        """Keep an uploaded image apart until the worker normalizes it; its path under the storage.

        Raises ``ImageTooLargeError`` past ``max_bytes`` and ``UnsupportedImageError`` if it is not JPEG, PNG or
        WebP by its first bytes; nothing is left behind then.
        """

    @abstractmethod
    def upload_path(self, upload: str) -> Path | None:
        """The file of an upload saved before, if it is still there and inside the storage."""

    @abstractmethod
    def thumbnail_work_path(self, video_id: UUID, request_id: UUID) -> Path:
        """Where the worker writes a new thumbnail before it is put in place (an empty, fresh folder)."""

    @abstractmethod
    def install_thumbnail(self, video_id: UUID, made: Path) -> str:
        """Put ``made`` in place of the clip's thumbnail in one move; its path under the storage."""

    @abstractmethod
    def discard_thumbnail_work(self, video_id: UUID, request_id: UUID, upload: str | None) -> None:
        """Remove what a request left: its work folder and its upload."""


class VideoTranscoder(ABC):
    @abstractmethod
    def transcode(self, video_id: UUID) -> VideoProcessingResult:
        """The variants and the thumbnail, a frame at the default instant kept inside the clip (B-128)."""

    @abstractmethod
    def extract_thumbnail(self, video_id: UUID, at_seconds: float, output: Path) -> None:
        """A frame of the original at ``at_seconds`` (kept inside the clip), sized like the processing's thumbnail."""

    @abstractmethod
    def normalize_image(self, source: Path, output: Path) -> None:
        """An image to JPEG, at most 1280 px wide, without metadata. Raises ``ThumbnailError`` if it is not an image."""


class ClipReadyNotifier(ABC):
    """Tells an outside channel (Discord) that a clip is ready, if it is on and the clip is ready.

    Whether the clip may be shown outside (the ACL) is decided before calling it.
    """

    @abstractmethod
    def notify_video_ready(self, video: Video):
        """Returns whether it was sent and, if not, why; raises if the channel failed (a temporary failure)."""
