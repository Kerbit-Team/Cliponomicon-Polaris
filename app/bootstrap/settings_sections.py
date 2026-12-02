"""Every configuration section of the instance (decision 32a). A module's new section goes here."""

from app.bootstrap.messaging import MessagingSettings
from app.bootstrap.workers import SupervisorSettings
from app.modules.access.wiring import AccessSettings
from app.modules.accounts.public import CorsSettings, OidcSettings, SessionSettings
from app.modules.backups.public import BackupSettings
from app.modules.interactions.public import InteractionsSettings
from app.modules.media.public import ProcessingSettings, ThumbnailSettings, UploadSettings
from app.modules.notifications.public import DiscordSettings
from app.modules.orchestration.public import OrchestrationSettings
from app.modules.settings.public import register_sections
from app.modules.steam.public import SteamSettings
from app.modules.videos.public import VideosSettings

# Menu order of the backoffice «Configuración» group.
SETTINGS_SECTIONS = (
    SessionSettings,
    OidcSettings,
    CorsSettings,
    VideosSettings,
    AccessSettings,
    UploadSettings,
    ProcessingSettings,
    ThumbnailSettings,
    InteractionsSettings,
    DiscordSettings,
    SteamSettings,
    MessagingSettings,
    OrchestrationSettings,
    SupervisorSettings,
    BackupSettings,
)


def register_settings_sections() -> None:
    register_sections(*SETTINGS_SECTIONS)
