from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.modules.accounts.application.login import LoginResult
from app.modules.accounts.application.register import PublicUser
from app.modules.accounts.domain.sessions import AuthSession
from app.modules.accounts.domain.user import AuthProvider, User, UserRole


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=100)
    password: str = Field(min_length=8, max_length=128)
    role: UserRole = UserRole.USER

    @field_validator("username", mode="before")
    @classmethod
    def username_must_not_be_blank(cls, value: str) -> str:
        username = value.strip()
        if not username:
            raise ValueError("username cannot be blank")
        return username


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=128)
    remember_me: bool = False

    @field_validator("username", mode="before")
    @classmethod
    def username_must_not_be_blank(cls, value: str) -> str:
        username = value.strip()
        if not username:
            raise ValueError("username cannot be blank")
        return username


class OidcAuthorizeResponse(BaseModel):
    authorization_url: str
    state: str


class OidcCallbackRequest(BaseModel):
    code: str = Field(min_length=1)
    state: str = Field(min_length=1)


class OidcExchangeRequest(BaseModel):
    code: str = Field(min_length=1, max_length=200)


class RefreshTokenRequest(BaseModel):
    refresh_token: str | None = None  # None or absent: the cookie is used


class UserResponse(BaseModel):
    id: UUID
    username: str
    display_name: str | None
    bio: str | None
    ldap: bool
    auth_provider: AuthProvider
    oidc_subject: str | None
    oidc_email: str | None
    oidc_name: str | None
    oidc_groups: list[str]
    role: UserRole
    is_active: bool
    last_seen_version: str | None
    last_login_at: datetime | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_public_user(cls, user: PublicUser) -> "UserResponse":
        return cls(
            id=user.id,
            username=user.username,
            display_name=user.display_name,
            bio=user.bio,
            ldap=user.ldap,
            auth_provider=user.auth_provider,
            oidc_subject=user.oidc_subject,
            oidc_email=user.oidc_email,
            oidc_name=user.oidc_name,
            oidc_groups=user.oidc_groups or [],
            role=user.role,
            is_active=user.is_active,
            last_seen_version=user.last_seen_version,
            last_login_at=user.last_login_at,
            created_at=user.created_at,
            updated_at=user.updated_at,
        )

    @classmethod
    def from_domain(cls, user: User) -> "UserResponse":
        return cls(
            id=user.id,
            username=user.username,
            display_name=user.display_name,
            bio=user.bio,
            ldap=user.ldap,
            auth_provider=user.auth_provider,
            oidc_subject=user.oidc_subject,
            oidc_email=user.oidc_email,
            oidc_name=user.oidc_name,
            oidc_groups=user.oidc_groups,
            role=user.role,
            is_active=user.is_active,
            last_seen_version=user.last_seen_version,
            last_login_at=user.last_login_at,
            created_at=user.created_at,
            updated_at=user.updated_at,
        )


class LoginResponse(BaseModel):
    access_token: str
    refresh_token: str | None  # None when it travels in the httpOnly cookie (Configuración › Sesión)
    token_type: str
    user: UserResponse

    @classmethod
    def from_result(cls, result: LoginResult) -> "LoginResponse":
        return cls(
            access_token=result.access_token,
            refresh_token=result.refresh_token,
            token_type=result.token_type,
            user=UserResponse.from_public_user(result.user),
        )


class SessionResponse(BaseModel):
    id: UUID
    client: str
    user_agent: str | None
    remember: bool
    created_at: datetime
    last_used_at: datetime
    expires_at: datetime
    current: bool = False

    @classmethod
    def from_domain(cls, session: AuthSession, *, current: bool = False) -> "SessionResponse":
        return cls(
            id=session.id,
            client=session.client.value,
            user_agent=session.user_agent,
            remember=session.remember,
            created_at=session.created_at,
            last_used_at=session.last_used_at,
            expires_at=session.expires_at,
            current=current,
        )
