from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from uuid import UUID


class VideoAspectRatio(str, Enum):
    RATIO_4_3 = "4:3"
    RATIO_16_9 = "16:9"
    RATIO_21_9 = "21:9"


class VideoProcessingStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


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
    aspect_ratio: VideoAspectRatio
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
