from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from uuid import UUID


class VideoVariantType(str, Enum):
    ORIGINAL = "original"
    ORIGINAL_AV1 = "original_av1"
    ORIGINAL_H264 = "original_h264"
    LOW_H264 = "low_h264"


@dataclass
class VideoVariant:
    id: UUID
    video_id: UUID
    variant_type: VideoVariantType
    codec: str
    container: str
    width: int
    height: int
    bitrate_kbps: int | None
    size_bytes: int
    path: str
    created_at: datetime


@dataclass
class VideoProcessingError:
    id: UUID
    video_id: UUID
    attempt: int
    error_type: str
    error_message: str
    job_id: str | None
    duration_ms: float | None
    created_at: datetime


@dataclass(frozen=True)
class ClipFiles:
    """What processing left for a clip: its variants and the last error, if any attempt failed."""

    variants: list[VideoVariant] = field(default_factory=list)
    latest_error: VideoProcessingError | None = None


@dataclass(frozen=True)
class VideoVariantCreate:
    variant_type: VideoVariantType
    codec: str
    container: str
    width: int
    height: int
    bitrate_kbps: int | None
    size_bytes: int
    path: str


@dataclass(frozen=True)
class VideoProcessingResult:
    width: int
    height: int
    aspect_ratio: str  # the value of a VideoAspectRatio of videos, "16:9"
    duration_seconds: float
    source_created_at: datetime | None
    thumbnail_path: str
    variants: list[VideoVariantCreate]


class PermanentProcessingError(Exception):
    """Processing the clip again will not help: its original is missing or cannot be read.

    Any other failure (FFmpeg stops half way, a time limit, the disk) is
    temporary and the orchestrator retries it (decision 18).
    """


class OriginalMissingError(PermanentProcessingError, FileNotFoundError):
    pass


class OriginalUnreadableError(PermanentProcessingError):
    """ffprobe cannot read the original: a corrupt file, or one without a video stream."""
