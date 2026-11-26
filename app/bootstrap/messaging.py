"""Messaging pieces that join shared with the settings module: the owner's settings for the relay (step 1.5c).

The relay and the bus live in ``app.shared``, which cannot read settings
(``shared`` depends on no module); bootstrap reads them and passes them in.
"""

from app.modules.settings.public import Field, SettingsSection, read_settings
from app.shared.domain.messaging import StreamLimits
from app.shared.infrastructure.messaging.relay import RelayConfig

MB = 1024 * 1024


class MessagingSettings(SettingsSection):
    """Outbox relay and event streams (decisions 10, 11 and 13)."""

    section_key = "messaging"
    section_title = "Mensajería"

    relay_poll_seconds: int = Field(
        5,
        ge=1,
        le=60,
        title="Revisión del outbox (segundos)",
        description="Cada cuánto mira el relay si hay mensajes sin publicar, por si se perdió el aviso.",
    )
    outbox_retention_days: int = Field(
        7, ge=0, le=365, title="Días que se guardan los mensajes publicados", description="0: no se borran nunca."
    )
    processed_retention_days: int = Field(
        14,
        ge=0,
        le=365,
        title="Días que se recuerdan los mensajes ya procesados",
        description="Conviene que sean más que los días de los eventos. 0: no se borran nunca.",
    )
    events_retention_days: int = Field(7, ge=1, le=365, title="Días que se guardan los eventos en NATS")
    events_max_size_mb: int = Field(1024, ge=16, title="Tamaño máximo de los eventos en NATS (MB)")
    jobs_max_size_mb: int = Field(1024, ge=16, title="Tamaño máximo de la cola de trabajos en NATS (MB)")


def relay_config() -> RelayConfig:
    current = read_settings(MessagingSettings)
    return RelayConfig(
        poll_seconds=current.relay_poll_seconds,
        outbox_retention_days=current.outbox_retention_days,
        processed_retention_days=current.processed_retention_days,
        limits=StreamLimits(
            events_max_age_days=current.events_retention_days,
            events_max_bytes=current.events_max_size_mb * MB,
            jobs_max_bytes=current.jobs_max_size_mb * MB,
        ),
    )


def signal_relay() -> None:
    """Installed as the outbox notifier of the API process (see ``create_app``)."""
    from app.shared.infrastructure.messaging.outbox import OUTBOX_SIGNAL
    from app.shared.wiring import get_event_bus

    get_event_bus().signal(OUTBOX_SIGNAL)
