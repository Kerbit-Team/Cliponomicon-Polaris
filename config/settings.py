from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


# Fixed by the code, not read from .env (decision 32c).
APP_NAME = "Cliponomicon Polaris"
APP_VERSION = "1.2.0"
JWT_ALGORITHM = "HS256"
# RQ queue; goes away with RQ in step 1.8.
VIDEO_PROCESSING_QUEUE_NAME = "video-processing"


class Settings(BaseSettings):
    """What the process needs to start and connect (decision 32c).

    Everything an owner can tune lives in the settings sections of each module
    and is edited in the backoffice; it is not read from .env.
    """

    app_root_path: str = ""
    app_env: str = "local"
    log_level: str | None = None
    log_format: str = "pretty"
    database_url: str
    video_storage_path: str = "/app/storage/videos"
    secret_key: str
    # Encrypts secret settings stored in the database (decision 32b). Generate it with `app generate-key`.
    encryption_key: str | None = None
    redis_url: str = "redis://redis:6379/0"
    # NATS JetStream: event bus and job queue (decision 10, step 1.5b).
    nats_url: str = "nats://nats:4222"

    @field_validator("app_root_path")
    @classmethod
    def normalize_app_root_path(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized or normalized == "/":
            return ""
        return normalized if normalized.startswith("/") else f"/{normalized}"

    @field_validator("log_format")
    @classmethod
    def validate_log_format(cls, value: str) -> str:
        normalized = value.lower().strip()
        if normalized not in {"pretty", "json"}:
            raise ValueError("log_format must be 'pretty' or 'json'")
        return normalized

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.upper().strip()
        if normalized not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError("log_level must be a standard logging level")
        return normalized

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
