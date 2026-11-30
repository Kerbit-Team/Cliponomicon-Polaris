from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from uuid import UUID

from app.shared.domain.actor import ROLE_RANKS, Role, has_role_at_least  # noqa: F401


class AuthProvider(str, Enum):
    LOCAL = "local"
    OIDC = "oidc"


# What an SSO account keeps as its password: no bcrypt hash matches it, so it never signs in locally.
OIDC_PASSWORD_HASH = "!oidc"


# The role list lives in shared so that Actor can carry it (B-086, step 0.6).
# UserRole stays as another name for Role until it is renamed everywhere.
UserRole = Role


def can_create_user_with_role(creator_role: UserRole, target_role: UserRole) -> bool:
    if target_role == UserRole.SUPER_ADMIN:
        return False

    if creator_role == UserRole.SUPER_ADMIN:
        return target_role in {UserRole.ADMIN, UserRole.USER}

    if creator_role == UserRole.ADMIN:
        return target_role == UserRole.USER

    return False


def can_manage_user(manager_role: UserRole, target_role: UserRole) -> bool:
    return ROLE_RANKS[manager_role] > ROLE_RANKS[target_role]


@dataclass
class User:
    id: UUID
    username: str
    display_name: str | None
    bio: str | None
    avatar_image: bytes | None
    password_hash: str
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


@dataclass
class UserCreate:
    username: str
    display_name: str | None
    bio: str | None
    avatar_image: bytes | None
    password_hash: str
    ldap: bool
    auth_provider: AuthProvider = AuthProvider.LOCAL
    oidc_subject: str | None = None
    oidc_email: str | None = None
    oidc_name: str | None = None
    oidc_groups: list[str] | None = None
    role: UserRole = UserRole.USER
