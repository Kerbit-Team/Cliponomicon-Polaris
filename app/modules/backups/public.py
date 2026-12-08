"""What other modules (and app.bootstrap) may use from backups (B-080)."""

from app.modules.backups.domain.events import CopiesDeletionRequested, DestinationSaved
from app.modules.backups.domain.jobs import CheckDestination, DeleteCopies, RunDatabaseBackup, RunVideoBackup
from app.modules.backups.domain.model import INSTANCE_NAME_PATTERN
from app.modules.settings.public import Field, SettingsSection

__all__ = [
    "BackupSettings",
    "CheckDestination",
    "CopiesDeletionRequested",
    "DeleteCopies",
    "DestinationSaved",
    "RunDatabaseBackup",
    "RunVideoBackup",
]


class BackupSettings(SettingsSection):
    """Configuration of the backups (decision 38a); the frequency of each kind is its scheduled task."""

    section_key = "backups"
    section_title = "Copias de seguridad"

    instance_name: str = Field(
        "polaris",
        pattern=INSTANCE_NAME_PATTERN,
        title="Nombre de la instancia",
        description=(
            "Carpeta de esta instancia dentro de cada destino, y lo que se escribe para confirmar una restauración. "
            "Minúsculas, números y guiones."
        ),
    )
    max_database_copies: int = Field(
        14, ge=1, le=365, title="Copias de la base", description="Las más antiguas se borran al terminar una nueva."
    )
    max_video_copies: int = Field(
        4,
        ge=1,
        le=52,
        title="Copias de vídeos",
        description=(
            "Copias de una cadena: una completa y sus incrementales. Al llenarse, la siguiente es completa y la cadena "
            "anterior se borra cuando termina."
        ),
    )
