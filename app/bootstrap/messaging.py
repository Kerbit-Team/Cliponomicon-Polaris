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
        title="Revisión outbox (s)",
        description="Cada cuánto mira el relay si hay mensajes sin publicar, por si se perdió el aviso.",
    )
    outbox_retention_days: int = Field(
        7, ge=0, le=365, title="Publicados (días)", description="Días que se guardan los mensajes publicados del outbox. 0: no se borran nunca."
    )
    processed_retention_days: int = Field(
        14,
        ge=0,
        le=365,
        title="Procesados (días)",
        description="Días que se recuerdan los mensajes ya procesados. Conviene que sean más que los días de los eventos. 0: no se borran nunca.",
    )
    events_retention_days: int = Field(7, ge=1, le=365, title="Eventos NATS (días)", description="Días que se guardan los eventos en NATS.")
    events_max_size_mb: int = Field(1024, ge=16, title="Eventos NATS (MB)", description="Tamaño máximo de los eventos en NATS.")
    jobs_max_size_mb: int = Field(1024, ge=16, title="Cola de trabajos (MB)", description="Tamaño máximo de la cola de trabajos en NATS.")
    job_heartbeat_seconds: int = Field(
        30,
        ge=5,
        le=600,
        title="Aviso en marcha (s)",
        description="Cada cuánto dice un trabajo largo que sigue vivo. Sin aviso en el triple de este tiempo, "
        "otro ejecutor lo retoma.",
    )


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


def job_heartbeat_seconds() -> float:
    return read_settings(MessagingSettings).job_heartbeat_seconds


def job_alive_seconds() -> float:
    """How often a running job tells the orchestrator it is alive: a third of «Orquestación › Sin respuesta» (B-080)."""
    from app.modules.orchestration.public import OrchestrationSettings

    return read_settings(OrchestrationSettings).step_timeout_minutes * 60 / 3


def job_routes() -> tuple:
    """Every order the instance knows how to run: each module lists its own in its ``wiring.py`` (``JOB_ROUTES``)."""
    from app.modules.access.wiring import JOB_ROUTES as ACCESS_JOB_ROUTES
    from app.modules.accounts.wiring import JOB_ROUTES as ACCOUNTS_JOB_ROUTES
    from app.modules.backups.wiring import JOB_ROUTES as BACKUPS_JOB_ROUTES
    from app.modules.clippers.wiring import JOB_ROUTES as CLIPPERS_JOB_ROUTES
    from app.modules.discovery.wiring import JOB_ROUTES as DISCOVERY_JOB_ROUTES
    from app.modules.interactions.wiring import JOB_ROUTES as INTERACTIONS_JOB_ROUTES
    from app.modules.media.wiring import JOB_ROUTES as MEDIA_JOB_ROUTES
    from app.modules.notifications.wiring import JOB_ROUTES as NOTIFICATIONS_JOB_ROUTES
    from app.modules.orchestration.wiring import JOB_ROUTES as ORCHESTRATION_JOB_ROUTES
    from app.modules.videos.wiring import JOB_ROUTES as VIDEOS_JOB_ROUTES

    return (
        *ACCESS_JOB_ROUTES, *ACCOUNTS_JOB_ROUTES, *BACKUPS_JOB_ROUTES, *CLIPPERS_JOB_ROUTES, *DISCOVERY_JOB_ROUTES,
        *INTERACTIONS_JOB_ROUTES, *MEDIA_JOB_ROUTES,
        *NOTIFICATIONS_JOB_ROUTES, *ORCHESTRATION_JOB_ROUTES, *VIDEOS_JOB_ROUTES,
    )


def signal_relay() -> None:
    """Installed as the outbox notifier of the API process (see ``create_app``)."""
    from app.shared.infrastructure.messaging.outbox import OUTBOX_SIGNAL
    from app.shared.wiring import get_event_bus

    get_event_bus().signal(OUTBOX_SIGNAL)
