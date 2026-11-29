"""What other modules (and app.bootstrap) may use from notifications: its orders and its settings (B-079, B-102)."""

from pydantic import field_validator

from app.modules.notifications.domain.jobs import NotifyCarousel, NotifyClipReady
from app.modules.settings.public import Field, SecretStr, SettingsSection

__all__ = ["DiscordSettings", "NotifyCarousel", "NotifyClipReady"]


class DiscordSettings(SettingsSection):
    """Discord notices (decisions 32a and 43). Same key as when it lived in media, so saved values stay (B-102)."""

    section_key = "discord"
    section_title = "Aviso en Discord"

    enabled: bool = Field(False, title="Activado")
    webhook_url: SecretStr | None = Field(
        None, title="Webhook de clips nuevos", description="Un aviso por clip, cuando termina de procesarse."
    )
    carousel_webhook_url: SecretStr | None = Field(
        None, title="Webhook del carrusel", description="Un mensaje al día con el carrusel. Vacío: no se publica."
    )
    public_clip_base_url: str | None = Field(
        None,
        pattern=r"^https?://[^/]+",
        title="URL pública de la API",
        description="Base de los enlaces /share que se publican, p. ej. https://api.example.com.",
    )
    frontend_clip_url: str | None = Field(
        None,
        pattern=r"^https?://[^/]+",
        title="Página de un clip en el frontend",
        description="Con {id} en el lugar del clip, p. ej. https://front.example.com/clips/{id}. Vacío: no se redirige.",
    )

    @field_validator("frontend_clip_url")
    @classmethod
    def _has_clip_id(cls, value: str | None) -> str | None:
        if value and "{id}" not in value:
            raise ValueError("Tiene que llevar {id}, donde va el clip.")
        return value
