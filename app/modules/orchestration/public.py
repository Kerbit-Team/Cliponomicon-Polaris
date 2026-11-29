"""What other modules (and app.bootstrap) may use from orchestration."""

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import field_validator

from app.modules.settings.public import Field, SettingsSection


class OrchestrationSettings(SettingsSection):
    """Retries, memory and clock of the orchestrator's flows and scheduled tasks (decisions 18, 19 and 21)."""

    section_key = "orchestration"
    section_title = "Orquestación"

    max_retries: int = Field(
        3, ge=0, le=10, title="Reintentos de un paso que falla", description="Después del primer intento. 0: no se reintenta."
    )
    first_retry_minutes: int = Field(1, ge=1, le=1440, title="Espera antes del primer reintento (minutos)")
    second_retry_minutes: int = Field(5, ge=1, le=1440, title="Espera antes del segundo reintento (minutos)")
    third_retry_minutes: int = Field(
        15,
        ge=1,
        le=1440,
        title="Espera antes del tercer reintento y siguientes (minutos)",
    )
    step_timeout_minutes: int = Field(
        60,
        ge=1,
        le=1440,
        title="Tiempo sin respuesta de un paso (minutos)",
        description="Pasado este tiempo sin resultado, el paso cuenta como fallido y se reintenta.",
    )
    dead_retention_days: int = Field(
        30, ge=0, le=3650, title="Días que se guardan los flujos muertos", description="0: no se borran nunca."
    )
    finished_retention_days: int = Field(
        30, ge=0, le=3650, title="Días que se guardan los flujos terminados", description="0: no se borran nunca."
    )
    timezone: str = Field(
        "Europe/Madrid",  # the carousel's day starts at midnight in Madrid (B-078, plan answer); before: UTC
        min_length=1,
        max_length=64,
        title="Zona horaria de las tareas programadas",
        description="Nombre IANA, p. ej. Europe/Madrid. Las horas de las tareas se leen en esta zona.",
    )

    @field_validator("timezone")
    @classmethod
    def _known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValueError(f"Zona horaria desconocida: {value}") from error
        return value
