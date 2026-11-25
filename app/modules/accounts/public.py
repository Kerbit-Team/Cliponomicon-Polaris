"""What other modules (and app.bootstrap) may use from accounts."""

from enum import Enum

from pydantic import field_validator

from app.modules.settings.public import Field, SecretStr, SettingsSection


class SessionSettings(SettingsSection):
    """How long the login tokens last (decision 32a; before: ACCESS_TOKEN_EXPIRE_MINUTES, REFRESH_TOKEN_EXPIRE_DAYS)."""

    section_key = "sessions"
    section_title = "Sesión"

    access_token_minutes: int = Field(
        15,
        ge=1,
        le=1440,
        title="Duración del token de acceso (minutos)",
        description="También es lo que dura la sesión del backoffice. Afecta a los tokens nuevos.",
    )
    refresh_token_days: int = Field(
        7,
        ge=1,
        le=365,
        title="Duración del token de refresco (días)",
        description="Tiempo durante el que se puede renovar la sesión sin volver a entrar. Afecta a los tokens nuevos.",
    )


class CorsSettings(SettingsSection):
    """Which web pages may call the API from a browser (decision 32a; before: CORS_ALLOWED_ORIGINS)."""

    section_key = "cors"
    section_title = "Acceso desde navegadores (CORS)"

    allowed_origins: list[str] = Field(
        [],
        title="Orígenes permitidos",
        description="Uno por línea, con esquema y sin barra final, p. ej. https://app.example.com. Vacío: ninguno.",
    )

    @field_validator("allowed_origins")
    @classmethod
    def origins_are_urls(cls, value: list[str]) -> list[str]:
        cleaned = [origin.strip().rstrip("/") for origin in value if origin.strip()]
        for origin in cleaned:
            if not origin.startswith(("http://", "https://")):
                raise ValueError(f"'{origin}' debe empezar por http:// o https://")
        return cleaned


class OidcDefaultRole(str, Enum):
    """Roles a person signing in with OIDC for the first time may get (never super_admin)."""

    USER = "user"
    ADMIN = "admin"


class OidcSettings(SettingsSection):
    """Sign-in with an OIDC provider such as Keycloak (decision 32a; before: OIDC_*)."""

    section_key = "oidc"
    section_title = "Inicio de sesión OIDC"

    enabled: bool = Field(False, title="Activado", description="Sin activar, /auth/oidc responde 503.")
    issuer_url: str | None = Field(None, title="Issuer", description="URL del realm o proveedor.")
    authorization_endpoint: str | None = Field(
        None, title="Endpoint de autorización", description="Vacío: se deduce del issuer."
    )
    token_endpoint: str | None = Field(None, title="Endpoint de token", description="Vacío: se deduce del issuer.")
    jwks_uri: str | None = Field(None, title="JWKS", description="Vacío: se deduce del issuer.")
    client_id: str | None = Field(None, title="Client ID")
    client_secret: SecretStr | None = Field(None, title="Client secret")
    scope: str = Field("openid profile email", min_length=1, title="Scopes")
    redirect_uri: str | None = Field(
        None,
        title="Redirect URI",
        description="Callback público de la API registrado en el proveedor, p. ej. https://api.example.com/auth/oidc/callback.",
    )
    allowed_frontend_domains: list[str] = Field(
        [],
        title="Dominios del frontend",
        description="Uno por línea. Dominios a los que se puede volver tras entrar. Vacío: los orígenes de CORS.",
    )
    frontend_callback_path: str = Field(
        "/login/oidc/callback",
        min_length=1,
        title="Ruta de callback del frontend",
        description="Debe existir en cada frontend permitido.",
    )
    default_role: OidcDefaultRole = Field(
        OidcDefaultRole.USER,
        title="Rol de las cuentas nuevas",
        description="Rol de quien entra por primera vez con OIDC (salvo que esté en el grupo de admins).",
    )
    admin_group: str | None = Field(
        None, title="Grupo de admins", description="Quien esté en este grupo del proveedor entra como admin."
    )
