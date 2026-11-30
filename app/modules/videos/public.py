"""What other modules (and app.bootstrap) may use from videos."""

from app.modules.settings.public import Field, SettingsSection
from app.modules.videos.application.access import clip_facts
from app.modules.videos.domain.events import ClipCreated, ClipDeleted, ClipUpdated

__all__ = ["ClipCreated", "ClipDeleted", "ClipUpdated", "VideosSettings", "clip_facts"]


class VideosSettings(SettingsSection):
    """Rules of a clip's metadata (decision 32a; before: MAX_VIDEO_TAGS)."""

    section_key = "videos"
    section_title = "Vídeos"

    max_tags_per_video: int = Field(
        6, ge=0, le=50, title="Etiquetas por vídeo", description="Máximo por vídeo. 0: los vídeos no pueden llevar etiquetas."
    )
