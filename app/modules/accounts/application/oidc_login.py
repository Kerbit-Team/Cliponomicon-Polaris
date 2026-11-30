import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol

from app.modules.accounts.application.login import AccessTokenService, InactiveUserError, LoginResult
from app.modules.accounts.application.register import user_to_public
from app.modules.accounts.application.sessions import OpenedSession, SessionTokens
from app.modules.accounts.domain.ports import UserPersistenceConflictError, UserRepository
from app.modules.accounts.domain.user import OIDC_PASSWORD_HASH, AuthProvider, User, UserCreate, UserRole
from app.shared.domain.unit_of_work import UnitOfWork


class OidcAuthenticationError(Exception):
    pass


@dataclass(frozen=True)
class OidcIdentity:
    subject: str
    name: str | None
    email: str | None
    groups: list[str]


class OidcProvider(Protocol):
    def authorization_url(self, *, state: str, redirect_uri: str) -> str:
        pass

    def authenticate(self, *, code: str, redirect_uri: str) -> OidcIdentity:
        pass


@dataclass(frozen=True)
class OidcLoginCommand:
    code: str
    redirect_uri: str
    user_agent: str | None = None


class OidcLogin:
    def __init__(
        self,
        user_repository: UserRepository,
        access_token_service: AccessTokenService,
        oidc_provider: OidcProvider,
        session_tokens: SessionTokens,
        unit_of_work: UnitOfWork,
        *,
        default_role: UserRole = UserRole.USER,
        admin_group: str | None = None,
    ) -> None:
        self.user_repository = user_repository
        self.access_token_service = access_token_service
        self.oidc_provider = oidc_provider
        self.session_tokens = session_tokens
        self.default_role = default_role
        self.admin_group = admin_group.strip() if admin_group and admin_group.strip() else None
        self.unit_of_work = unit_of_work

    def authorization_url(self, *, state: str, redirect_uri: str) -> str:
        return self.oidc_provider.authorization_url(state=state, redirect_uri=redirect_uri)

    def execute(self, command: OidcLoginCommand) -> LoginResult:
        """Sign in and return the tokens (``POST /auth/oidc/callback``, where they travel in a response body)."""
        user, opened = self._sign_in(command, for_exchange=False)
        return LoginResult(
            access_token=self.access_token_service.create_access_token(user, opened.session.id),
            refresh_token=opened.refresh_token,
            token_type="bearer",
            user=user_to_public(user),
            session=opened.session,
        )

    def start_exchange(self, command: OidcLoginCommand) -> str:
        """Sign in and return only a one-time code, for the browser redirect (decision 29, B-003)."""
        _, opened = self._sign_in(command, for_exchange=True)
        return opened.refresh_token

    def _sign_in(self, command: OidcLoginCommand, *, for_exchange: bool) -> tuple[User, OpenedSession]:
        identity = self.oidc_provider.authenticate(
            code=command.code,
            redirect_uri=command.redirect_uri,
        )
        user = self.user_repository.get_by_oidc_subject(identity.subject)

        if user is None:
            user = self._create_user(identity)
        else:
            user = self._refresh_user_claims(user, identity)
        # Saved before the active check, as before step 0.7: claims stay updated
        # even when an inactive user is rejected.
        self.unit_of_work.commit()

        if not user.is_active:
            raise InactiveUserError

        updated_user = self.user_repository.update(
            user.id,
            oidc_email=identity.email,
            oidc_name=identity.name,
            oidc_groups=identity.groups,
            last_login_at=datetime.now(timezone.utc),
        )
        if updated_user is not None:
            user = updated_user
        # No «Recuérdame» for OIDC: the provider keeps its own session (decision 30a).
        opened = self.session_tokens.open(
            user, remember=False, user_agent=command.user_agent, for_exchange=for_exchange
        )
        self.unit_of_work.commit()
        return user, opened

    def _create_user(self, identity: OidcIdentity) -> User:
        username = self._unique_username(identity)
        user = UserCreate(
            username=username,
            display_name=identity.name,
            bio=None,
            avatar_image=None,
            password_hash=OIDC_PASSWORD_HASH,
            ldap=True,
            auth_provider=AuthProvider.OIDC,
            oidc_subject=identity.subject,
            oidc_email=identity.email,
            oidc_name=identity.name,
            oidc_groups=identity.groups,
            role=self._role_for_identity(identity),
        )

        try:
            return self.user_repository.create(user)
        except UserPersistenceConflictError as error:
            raise OidcAuthenticationError("OIDC user could not be created") from error

    def _role_for_identity(self, identity: OidcIdentity) -> UserRole:
        if self.admin_group is not None and any(
            group.strip().casefold() == self.admin_group.casefold()
            for group in identity.groups
        ):
            return UserRole.ADMIN
        return self.default_role

    def _refresh_user_claims(self, user: User, identity: OidcIdentity) -> User:
        updated_user = self.user_repository.update(
            user.id,
            display_name=identity.name,
            oidc_email=identity.email,
            oidc_name=identity.name,
            oidc_groups=identity.groups,
        )
        return updated_user or user

    def _unique_username(self, identity: OidcIdentity) -> str:
        base = _candidate_username(identity)
        candidate = base
        suffix = _short_subject(identity.subject)
        counter = 1

        while self.user_repository.get_by_username(candidate) is not None:
            candidate = f"{base}-{suffix}" if counter == 1 else f"{base}-{suffix}-{counter}"
            counter += 1

        return candidate


def _candidate_username(identity: OidcIdentity) -> str:
    raw = identity.email or identity.name or identity.subject
    local_part = raw.split("@", maxsplit=1)[0]
    normalized = re.sub(r"[^a-zA-Z0-9_.-]+", "-", local_part).strip("-_.").lower()
    return normalized[:100] or _short_subject(identity.subject)


def _short_subject(subject: str) -> str:
    normalized = re.sub(r"[^a-zA-Z0-9]+", "", subject).lower()
    return (normalized or "oidc")[:12]
