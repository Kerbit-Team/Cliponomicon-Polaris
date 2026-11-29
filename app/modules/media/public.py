"""What other modules (and app.bootstrap) may use from media."""

from pydantic import field_validator, model_validator

from app.modules.media.application.retry_processing import (  # noqa: F401 (public: retry a clip's processing)
    RetryProcessingError,
    RetryVideoNotFoundError,
    RetryVideoProcessing,
    VideoAlreadyProcessedError,
    VideoNotFailedError,
)
from app.modules.media.application.worker_events import (  # noqa: F401 (public: read worker events, until B-134)
    GetWorkerEvent,
    ListWorkerEvents,
    WorkerEventNotFoundError,
)
from app.modules.media.domain.media import VideoProcessingStatus  # noqa: F401 (public: clip processing states)
from app.modules.media.domain.operations import (  # noqa: F401 (public: worker-event data, until B-134)
    NewWorkerEvent,
    WorkerEvent,
    WorkerEventFilters,
    WorkerEventLog,
    WorkerEventPage,
)
from app.modules.media.domain.events import ProcessingRequested, ThumbnailChangeRequested  # noqa: F401 (public: events media writes)
from app.modules.media.domain.jobs import (  # noqa: F401 (public: orders media runs)
    DeleteClipFiles,
    ExtractThumbnail,
    NormalizeThumbnail,
    NotifyClipReady,
    ProcessClip,
)
from app.modules.settings.public import Field, SecretStr, SettingsSection

MB = 1024 * 1024


def record_worker_event(event: "NewWorkerEvent") -> None:
    """Save a worker event on its own session; errors are logged, never raised (for the worker)."""
    from app.modules.media.infrastructure.worker_events import record_worker_event_safely
    from app.shared.infrastructure.db.session import SessionLocal

    record_worker_event_safely(event, SessionLocal)


class UploadSettings(SettingsSection):
    """What a clip file must meet to be accepted (decision 32a; before: MAX_VIDEO_*, VIDEO_ALLOWED_MIME_TYPES).

    Each limit is optional: empty means no limit on that side.
    """

    section_key = "uploads"
    section_title = "Subidas"

    min_size_mb: int | None = Field(None, ge=1, title="Tamaño mínimo (MB)", description="Vacío: sin mínimo.")
    max_size_mb: int | None = Field(500, ge=1, title="Tamaño máximo (MB)", description="Vacío: sin máximo.")
    min_duration_seconds: int | None = Field(
        None, ge=1, title="Duración mínima (segundos)", description="Vacío: sin mínimo."
    )
    max_duration_seconds: int | None = Field(
        300, ge=1, title="Duración máxima (segundos)", description="Vacío: sin máximo."
    )
    allowed_mime_types: list[str] = Field(
        ["video/mp4", "video/webm"],
        min_length=1,
        title="Tipos de vídeo admitidos",
        description="Uno por línea, p. ej. video/mp4.",
    )

    @field_validator("allowed_mime_types")
    @classmethod
    def mime_types_are_video(cls, value: list[str]) -> list[str]:
        cleaned = [item.strip().lower() for item in value if item.strip()]
        for item in cleaned:
            if not item.startswith("video/"):
                raise ValueError(f"'{item}' no es un tipo de vídeo (debe empezar por video/)")
        if not cleaned:
            raise ValueError("hace falta al menos un tipo")
        return cleaned

    @model_validator(mode="after")
    def minimum_not_above_maximum(self) -> "UploadSettings":
        if self.min_size_mb is not None and self.max_size_mb is not None and self.min_size_mb > self.max_size_mb:
            raise ValueError("el tamaño mínimo no puede ser mayor que el máximo")
        if (
            self.min_duration_seconds is not None
            and self.max_duration_seconds is not None
            and self.min_duration_seconds > self.max_duration_seconds
        ):
            raise ValueError("la duración mínima no puede ser mayor que la máxima")
        return self

    @property
    def min_size_bytes(self) -> int | None:
        return self.min_size_mb * MB if self.min_size_mb is not None else None

    @property
    def max_size_bytes(self) -> int | None:
        return self.max_size_mb * MB if self.max_size_mb is not None else None


class ProcessingSettings(SettingsSection):
    """How long FFmpeg may take (decision 32a; before: VIDEO_PROCESSING_*). Retries are the orchestrator's."""

    section_key = "processing"
    section_title = "Procesado"

    job_timeout_seconds: int = Field(
        900,
        ge=60,
        le=14400,
        title="Tiempo máximo por trabajo (segundos)",
        description="Límite de cada paso de FFmpeg; si se pasa, se corta y se reintenta. Los reintentos son los de «Orquestación».",
    )


class ThumbnailSettings(SettingsSection):
    """The default thumbnail and the images people upload as one (decision 36, B-074). Before: second 1, fixed (B-128)."""

    section_key = "thumbnails"
    section_title = "Miniaturas"

    default_at_seconds: float = Field(
        0.0,
        ge=0,
        le=3600,
        title="Instante por defecto (segundos)",
        description=(
            "Fotograma que se usa al procesar un clip y al restablecer su miniatura. Si el clip es más corto, se usa "
            "su último fotograma. No cambia las miniaturas que ya existen."
        ),
    )
    max_image_mb: int = Field(
        5, ge=1, le=50, title="Tamaño máximo de una imagen subida (MB)", description="JPEG, PNG o WebP."
    )


class DiscordSettings(SettingsSection):
    """Message to a Discord channel when a public clip is ready (decision 32a; before: DISCORD_*, PUBLIC_CLIP_BASE_URL)."""

    section_key = "discord"
    section_title = "Aviso en Discord"

    enabled: bool = Field(False, title="Activado")
    webhook_url: SecretStr | None = Field(None, title="Webhook de Discord")
    public_clip_base_url: str | None = Field(
        None,
        pattern=r"^https?://[^/]+",
        title="URL pública de los clips",
        description="Base de los enlaces que se publican, p. ej. https://api.example.com.",
    )
