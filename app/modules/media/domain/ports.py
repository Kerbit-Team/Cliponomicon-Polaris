from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import BinaryIO
from uuid import UUID

from app.modules.media.domain.media import ClipFiles, VideoProcessingResult, VideoVariantCreate, VideoVariantType


class ProcessingRecords(ABC):
    """The variants and the errors of each clip: what ``media`` keeps of its processing.

    The status of the clip is of ``videos`` (``ClipProcessing``); both are
    saved in the same commit, the clip's first, so a clip deleted meanwhile
    is noticed before writing anything that points at it.
    """

    @abstractmethod
    def replace_variants(self, video_id: UUID, variants: list[VideoVariantCreate]) -> None:
        """These are now the only variants of the clip; an empty list leaves none."""

    @abstractmethod
    def add_error(
        self, video_id: UUID, *, error_type: str, error_message: str, job_id: str | None, duration_ms: float | None
    ) -> None:
        """One more failed attempt; its number follows the last one's."""


class FilesOfClips(ABC):
    """The variants and the last processing error of several clips, for who shows them (``videos``)."""

    @abstractmethod
    def read(self, video_ids: list[UUID]) -> dict[UUID, ClipFiles]:
        """By clip; one without variants or errors may be left out. It does not check the ACL."""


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
    def size_of(self, video_id: UUID) -> int:
        """The bytes of the clip's original, variants and thumbnail; the work folders do not count."""

    @abstractmethod
    def free_bytes(self) -> int | None:
        """What is left on the disk of the storage; ``None`` if it cannot be read."""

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
