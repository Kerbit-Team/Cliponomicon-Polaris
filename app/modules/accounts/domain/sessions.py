"""Sign-in sessions behind the refresh tokens (decisions 25 and 30, B-067)."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum
from uuid import UUID


class SessionClient(StrEnum):
    API = "api"  # the frontend: refresh token, rotation
    BACKOFFICE = "backoffice"  # the backoffice cookie: the same secret for the whole session


class RevokeReason(StrEnum):
    LOGOUT = "logout"
    REUSED = "reused"  # an old refresh token came back: someone may have copied it
    PASSWORD_RESET = "password_reset"
    CODE_REUSED = "code_reused"  # an OIDC one-time code came back after its exchange: someone may have read the URL
    CLOSED = "closed"  # its user closed it from the list of sessions
    CLOSED_BY_ADMIN = "closed_by_admin"
    PASSWORD_CHANGED = "password_changed"
    DEACTIVATED = "deactivated"
    MERGED = "merged"  # its account was merged into another (B-082)


@dataclass(frozen=True)
class SessionPolicy:
    """How long a session lives (decision 30a); the values come from the «Sesión» settings."""

    browser_hours: int = 12  # without «Recuérdame», counted from the sign-in
    remember_days: int = 30  # with «Recuérdame», counted from the last use
    absolute_days: int = 90  # never longer than this from the sign-in
    reuse_grace_seconds: int = 30  # the token just replaced still works once in this window (two tabs at once)

    def first_expiry(self, now: datetime, remember: bool) -> datetime:
        if remember:
            return min(now + timedelta(days=self.remember_days), self.absolute_expiry(now))
        return min(now + timedelta(hours=self.browser_hours), self.absolute_expiry(now))

    def absolute_expiry(self, signed_in_at: datetime) -> datetime:
        return signed_in_at + timedelta(days=self.absolute_days)


@dataclass(frozen=True)
class AuthSession:
    id: UUID
    user_id: UUID
    user_agent: str | None
    remember: bool
    token_hash: str  # hash of the secret of the only refresh token that is valid now
    created_at: datetime
    last_used_at: datetime
    expires_at: datetime
    absolute_expires_at: datetime
    revoked_at: datetime | None = None
    revoked_reason: RevokeReason | None = None
    previous_token_hash: str | None = None  # the one the last refresh replaced
    rotated_at: datetime | None = None
    exchange_until: datetime | None = None  # set while it waits for its OIDC code to be exchanged (decision 29)
    exchange_code_hash: str | None = None  # the OIDC code once exchanged, to spot it if it comes back
    client: SessionClient = SessionClient.API

    def is_open(self, now: datetime) -> bool:
        return self.revoked_at is None and now < self.expires_at

    def is_live(self, now: datetime) -> bool:
        """Open, and not an OIDC code that expired without its exchange: what the lists call «abierta»."""
        return self.is_open(now) and (self.exchange_until is None or now < self.exchange_until)

    @property
    def waiting_exchange(self) -> bool:
        return self.exchange_until is not None

    def exchanged(self, token_hash: str, now: datetime) -> "AuthSession":
        """The session once its one-time code is swapped for a refresh token.

        The code moves to ``exchange_code_hash``, not to ``previous_token_hash``, so it
        never falls in the grace window of a refresh.
        """
        return replace(
            self,
            token_hash=token_hash,
            exchange_code_hash=self.token_hash,
            exchange_until=None,
            last_used_at=now,
        )

    def is_exchanged_code(self, token_hash: str) -> bool:
        return not self.waiting_exchange and self.exchange_code_hash == token_hash

    def accepts_previous(self, token_hash: str, now: datetime, policy: SessionPolicy) -> bool:
        """Whether ``token_hash`` is the token just replaced and still inside the grace window."""
        return (
            self.previous_token_hash == token_hash
            and self.rotated_at is not None
            and now - self.rotated_at <= timedelta(seconds=policy.reuse_grace_seconds)
        )

    def used(self, now: datetime, policy: SessionPolicy) -> "AuthSession":
        """The session after a use: a later expiry only with «Recuérdame», never past the cap."""
        expires_at = self.expires_at
        if self.remember:
            expires_at = min(now + timedelta(days=policy.remember_days), self.absolute_expires_at)
        return replace(self, last_used_at=now, expires_at=expires_at)

    def rotated(self, token_hash: str, now: datetime, policy: SessionPolicy) -> "AuthSession":
        """The session after a refresh: new secret, used now.

        The replaced secret becomes ``previous_token_hash``; one older than that never works again.
        """
        return replace(
            self.used(now, policy), token_hash=token_hash, previous_token_hash=self.token_hash, rotated_at=now
        )

    def revoked(self, reason: RevokeReason, now: datetime) -> "AuthSession":
        return replace(self, revoked_at=now, revoked_reason=reason)


@dataclass(frozen=True)
class RefreshToken:
    """``<session id>.<secret>``: the id finds the session, the secret proves it is the current token."""

    session_id: UUID
    secret: str

    def __str__(self) -> str:
        return f"{self.session_id}.{self.secret}"

    @classmethod
    def parse(cls, value: str) -> "RefreshToken | None":
        """None when it is not of this format (an old JWT refresh token, for instance)."""
        session_id, separator, secret = value.strip().partition(".")
        if not separator or not secret or "." in secret:
            return None
        try:
            return cls(UUID(session_id), secret)
        except ValueError:
            return None


@dataclass(frozen=True)
class SessionFilters:
    """With ``lower_roles``, only sessions of users with those roles or of ``own_user_id`` (an admin's view)."""

    username: str | None = None  # contains, ignoring case
    open_at: datetime | None = None  # only the ones open at that moment
    closed_at: datetime | None = None  # only the ones already closed at that moment
    user_id: UUID | None = None
    own_user_id: UUID | None = None
    lower_roles: tuple[str, ...] | None = None  # None: every role


@dataclass(frozen=True)
class SessionRow:
    session: AuthSession
    username: str
    role: str


@dataclass(frozen=True)
class SessionPage:
    items: list[SessionRow]
    total: int


class SessionRepository(ABC):
    """The ``auth_sessions`` table; like every repository, it does not commit."""

    @abstractmethod
    def add(self, session: AuthSession) -> None: ...

    @abstractmethod
    def get(self, session_id: UUID, *, lock: bool = False) -> AuthSession | None:
        """``lock``: hold the row until the commit, so two refreshes of one token cannot both win."""

    @abstractmethod
    def save(self, session: AuthSession) -> None: ...

    @abstractmethod
    def revoke_all(self, user_id: UUID, reason: RevokeReason, now: datetime, *, keep: UUID | None = None) -> int:
        """Revoke every session of the user not revoked yet, but ``keep``; returns how many."""

    @abstractmethod
    def search(self, filters: SessionFilters, *, limit: int, offset: int) -> SessionPage:
        """Most recently used first."""

    @abstractmethod
    def purge(self, closed_before: datetime) -> int:
        """Delete sessions revoked, expired or whose OIDC code expired before that moment; returns how many."""
