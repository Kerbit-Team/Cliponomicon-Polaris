"""What other modules (and app.bootstrap) may use from accounts."""

from enum import Enum

from pydantic import field_validator, model_validator

from app.modules.accounts.domain.events import UsersMerged  # noqa: F401 (public: events accounts emits)
from app.modules.accounts.domain.jobs import DeleteMergedUser, PurgeSessions  # noqa: F401 (public: orders accounts runs)
from app.modules.accounts.domain.ports import UserName, UserNames  # noqa: F401 (public: names of accounts)
from app.modules.settings.public import Field, SecretStr, SettingsSection


class RefreshTokenDelivery(str, Enum):
    """Where the client gets its refresh token (decision 30b)."""

    COOKIE = "cookie"  # httpOnly cookie: frontend and API on the same site
    BODY = "body"  # in the response body: frontend and API on different sites; less safe


class SessionSettings(SettingsSection):
    """How long sign-ins last and how the refresh token travels (decisions 30a and 30b, B-067).

    Before: ACCESS_TOKEN_EXPIRE_MINUTES and REFRESH_TOKEN_EXPIRE_DAYS (decision 32a).
    """

    section_key = "sessions"
    section_title = "Sesión"

    access_token_minutes: int = Field(
        15,
        ge=1,
        le=1440,
        title="Token de acceso (min)",
        description="Cuánto dura el token de acceso. También es lo que dura la sesión del backoffice. Afecta a los tokens nuevos.",
    )
    browser_session_hours: int = Field(
        12,
        ge=1,
        le=168,
        title="Sin «Recuérdame» (h)",
        description="Sesión sin «Recuérdame», desde el inicio de sesión. Además, la cookie se borra al cerrar el navegador.",
    )
    remember_days: int = Field(
        30, ge=1, le=365, title="Con «Recuérdame» (días)", description="Sesión con «Recuérdame», desde el último uso: cada renovación la alarga."
    )
    absolute_days: int = Field(
        90,
        ge=1,
        le=3650,
        title="Tope de sesión (días)",
        description="Desde el inicio de sesión, con o sin «Recuérdame». Después hay que volver a entrar.",
    )
    reuse_grace_seconds: int = Field(
        30,
        ge=0,
        le=300,
        title="Margen al renovar (s)",
        description=(
            "Tras renovar, el token anterior aún sirve una vez durante este tiempo, para dos pestañas que renuevan a "
            "la vez. Fuera de él, reutilizarlo cierra la sesión. 0: sin margen."
        ),
    )
    closed_retention_days: int = Field(
        30,
        ge=0,
        le=3650,
        title="Retención (días)",
        description="Sesiones cerradas o caducadas: la purga diaria borra las de hace más de estos días. 0: no se borran.",
    )
    refresh_token_delivery: RefreshTokenDelivery = Field(
        RefreshTokenDelivery.COOKIE,
        title="Entrega del token de refresco",
        description=(
            "cookie: en una cookie httpOnly, para frontend y API en el mismo dominio o subdominios. "
            "body: en la respuesta, para dominios distintos; es menos seguro."
        ),
    )
    cookie_domain: str | None = Field(
        None,
        title="Dominio de la cookie",
        description="Vacío: el de la API. Para compartirla con subdominios, el dominio común (p. ej. example.com).",
    )

    @field_validator("cookie_domain")
    @classmethod
    def bare_domain(cls, value: str | None) -> str | None:
        cleaned = (value or "").strip().lower().lstrip(".")
        if not cleaned:
            return None
        if "/" in cleaned or ":" in cleaned or " " in cleaned:
            raise ValueError("Solo el dominio, sin http://, puerto ni ruta")
        return cleaned

    @model_validator(mode="after")
    def absolute_covers_the_others(self) -> "SessionSettings":
        if self.absolute_days < self.remember_days or self.absolute_days * 24 < self.browser_session_hours:
            raise ValueError("El tope de una sesión no puede ser menor que las otras duraciones")
        return self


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
