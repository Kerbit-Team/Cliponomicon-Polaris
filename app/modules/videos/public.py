"""What other modules (and app.bootstrap) may use from videos."""

from app.modules.settings.public import Field, SettingsSection
from app.modules.videos.application.access import clip_facts
from app.modules.videos.application.clips import Clips
from app.modules.videos.application.errors import VideoNotFoundError, VideoPermissionError
from app.modules.videos.application.get_video import GetVideo
from app.modules.videos.domain.events import ClipCreated, ClipDeleted, ClipUpdated
from app.modules.videos.domain.jobs import ReassignClips
from app.modules.videos.domain.ports import ClipProcessing, ClipState, ProcessedClip
from app.modules.videos.domain.video import VideoAspectRatio, VideoProcessingStatus

__all__ = [
    "ClipCreated",
    "ClipDeleted",
    "ClipProcessing",
    "ClipState",
    "ClipUpdated",
    "Clips",
    "GetVideo",
    "ProcessedClip",
    "ReassignClips",
    "VideoAspectRatio",
    "VideoNotFoundError",
    "VideoPermissionError",
    "VideoProcessingStatus",
    "VideosSettings",
    "clip_facts",
]


class VideosSettings(SettingsSection):
    """Rules of a clip's metadata (decision 32a; before: MAX_VIDEO_TAGS)."""

    section_key = "videos"
    section_title = "Vídeos"

    max_tags_per_video: int = Field(
        6, ge=0, le=50, title="Etiquetas por vídeo", description="Máximo por vídeo. 0: los vídeos no pueden llevar etiquetas."
    )
