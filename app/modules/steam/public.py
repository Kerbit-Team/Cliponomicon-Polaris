"""What other modules (and app.bootstrap) may use from steam."""

from app.modules.settings.public import Field, SecretStr, SettingsSection


class SteamSettings(SettingsSection):
    """Keys and URLs of Steam and SteamGridDB (decision 32a; before: STEAM_* and STEAMGRIDDB_*)."""

    section_key = "steam"
    section_title = "Steam y SteamGridDB"

    steam_web_api_key: SecretStr | None = Field(
        None, title="Clave de la API web de Steam", description="Sin clave no se consulta Steam."
    )
    steam_web_api_base_url: str = Field(
        "https://api.steampowered.com", pattern=r"^https?://", title="URL de la API de Steam"
    )
    steamgriddb_api_key: SecretStr | None = Field(
        None, title="Clave de SteamGridDB", description="Sin clave no se buscan imágenes de juegos."
    )
    steamgriddb_api_base_url: str = Field(
        "https://www.steamgriddb.com/api/v2", pattern=r"^https?://", title="URL de la API de SteamGridDB"
    )
