"""Open, refresh and close the sessions behind the refresh tokens (decision 25, B-067)."""

import hashlib
import hmac
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import uuid4

from app.modules.accounts.domain.ports import UserRepository
from app.modules.accounts.domain.sessions import (
    AuthSession,
    RefreshToken,
    RevokeReason,
    SessionClient,
    SessionPolicy,
    SessionRepository,
)
from app.modules.accounts.domain.user import User
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)

SECRET_BYTES = 32
USER_AGENT_LENGTH = 255
BACKOFFICE_TOUCH_SECONDS = 60  # the backoffice writes the last use at most once a minute
EXCHANGE_SECONDS = 60  # life of an OIDC one-time code (decision 29)


class InvalidRefreshTokenError(Exception):
    """Unknown, expired, revoked or reused token, or an inactive user: the client must sign in again."""


class InvalidExchangeCodeError(Exception):
    """Unknown, expired or already used OIDC code, or an inactive user: the client must sign in again."""


def _hash(secret: str) -> str:
    # SHA-256 is enough: the secret is 256 random bits, not a password a person chose.
    return hashlib.sha256(secret.encode("ascii")).hexdigest()


@dataclass(frozen=True)
class OpenedSession:
    session: AuthSession
    refresh_token: str


class SessionTokens:
    """Creates sessions and their refresh tokens; the login use cases and the refresh share it."""

    def __init__(
        self,
        sessions: SessionRepository,
        policy: Callable[[], SessionPolicy],
        now: Callable[[], datetime],
    ) -> None:
        self.sessions = sessions
        self.policy = policy
        self.now = now

    def open(
        self,
        user: User,
        *,
        remember: bool,
        user_agent: str | None,
        for_exchange: bool = False,
        client: SessionClient = SessionClient.API,
    ) -> OpenedSession:
        """Add a session for ``user``; whoever signs in commits it with the rest of the login.

        With ``for_exchange`` the token is a one-time OIDC code instead (decision 29):
        the session cannot refresh until ``ExchangeCode`` swaps it, within a minute.
        """
        now, policy, secret = self.now(), self.policy(), secrets.token_urlsafe(SECRET_BYTES)
        session = AuthSession(
            id=uuid4(),
            user_id=user.id,
            user_agent=(user_agent or None) and user_agent[:USER_AGENT_LENGTH],
            remember=remember,
            token_hash=_hash(secret),
            created_at=now,
            last_used_at=now,
            expires_at=policy.first_expiry(now, remember),
            absolute_expires_at=policy.absolute_expiry(now),
            exchange_until=now + timedelta(seconds=EXCHANGE_SECONDS) if for_exchange else None,
            client=client,
        )
        self.sessions.add(session)
        return OpenedSession(session, str(RefreshToken(session.id, secret)))


@dataclass(frozen=True)
class RefreshResult:
    user: User
    session: AuthSession
    refresh_token: str


class RefreshSession:
    def __init__(
        self,
        sessions: SessionRepository,
        user_repository: UserRepository,
        policy: Callable[[], SessionPolicy],
        now: Callable[[], datetime],
        unit_of_work: UnitOfWork,
    ) -> None:
        self.sessions = sessions
        self.user_repository = user_repository
        self.policy = policy
        self.now = now
        self.unit_of_work = unit_of_work

    def execute(self, token: str) -> RefreshResult:
        """Swap a refresh token for a new one of the same session.

        Why it exists:
            Each refresh token works once (rotation, decision 25). When a token
            that is no longer the current one comes back, someone else may hold a
            copy, so the whole session is revoked and both sides must sign in
            again. The one exception is the token just replaced, inside the grace
            window of the settings: two tabs that refresh at once send the same
            token, and the second one gets a new token instead of a logout. The
            session row stays locked until the commit, so the two requests run
            one after the other.

        Raises:
            InvalidRefreshTokenError: unknown, expired, revoked or reused
                token, or a user that no longer exists or is inactive.
        """
        parsed = RefreshToken.parse(token)
        if parsed is None:
            raise InvalidRefreshTokenError
        now = self.now()
        session = self.sessions.get(parsed.session_id, lock=True)
        if session is None or not session.is_open(now) or session.waiting_exchange or session.client != SessionClient.API:
            raise InvalidRefreshTokenError
        presented, policy = _hash(parsed.secret), self.policy()
        if not hmac.compare_digest(session.token_hash, presented) and not session.accepts_previous(
            presented, now, policy
        ):
            self.sessions.save(session.revoked(RevokeReason.REUSED, now))
            self.unit_of_work.commit()
            logger.warning("Refresh token reused; session revoked session_id=%s user_id=%s", session.id, session.user_id)
            raise InvalidRefreshTokenError
        user = self.user_repository.get_by_id(session.user_id)
        if user is None or not user.is_active:
            raise InvalidRefreshTokenError

        secret = secrets.token_urlsafe(SECRET_BYTES)
        rotated = session.rotated(_hash(secret), now, policy)
        self.sessions.save(rotated)
        self.unit_of_work.commit()
        return RefreshResult(user, rotated, str(RefreshToken(session.id, secret)))


class ExchangeCode:
    def __init__(
        self,
        sessions: SessionRepository,
        user_repository: UserRepository,
        now: Callable[[], datetime],
        unit_of_work: UnitOfWork,
    ) -> None:
        self.sessions = sessions
        self.user_repository = user_repository
        self.now = now
        self.unit_of_work = unit_of_work

    def execute(self, code: str) -> RefreshResult:
        """Swap an OIDC one-time code for the first refresh token of its session (decision 29, B-003).

        Why it exists:
            The OIDC callback is a browser redirect, so whatever it carries ends
            up in the history and the proxy logs. It carries only this code,
            which works once and for a minute. A code that comes back after its
            exchange may have been read from the URL, so the session is revoked.

        Raises:
            InvalidExchangeCodeError: unknown, expired or already used code, or a
                user that no longer exists or is inactive.
        """
        parsed = RefreshToken.parse(code)
        if parsed is None:
            raise InvalidExchangeCodeError
        now = self.now()
        session = self.sessions.get(parsed.session_id, lock=True)
        if session is None or not session.is_open(now) or session.client != SessionClient.API:
            raise InvalidExchangeCodeError
        presented = _hash(parsed.secret)
        if session.is_exchanged_code(presented):
            self.sessions.save(session.revoked(RevokeReason.CODE_REUSED, now))
            self.unit_of_work.commit()
            logger.warning("OIDC code reused; session revoked session_id=%s user_id=%s", session.id, session.user_id)
            raise InvalidExchangeCodeError
        if (
            not session.waiting_exchange
            or now >= session.exchange_until
            or not hmac.compare_digest(session.token_hash, presented)
        ):
            raise InvalidExchangeCodeError
        user = self.user_repository.get_by_id(session.user_id)
        if user is None or not user.is_active:
            raise InvalidExchangeCodeError

        secret = secrets.token_urlsafe(SECRET_BYTES)
        exchanged = session.exchanged(_hash(secret), now)
        self.sessions.save(exchanged)
        self.unit_of_work.commit()
        return RefreshResult(user, exchanged, str(RefreshToken(session.id, secret)))


class Logout:
    def __init__(
        self,
        sessions: SessionRepository,
        now: Callable[[], datetime],
        unit_of_work: UnitOfWork,
        client: SessionClient = SessionClient.API,
    ) -> None:
        self.sessions = sessions
        self.now = now
        self.unit_of_work = unit_of_work
        self.client = client

    def execute(self, token: str | None) -> bool:
        """Close the session of a current refresh token; anything else is ignored. Returns whether one closed."""
        parsed = RefreshToken.parse(token) if token else None
        if parsed is None:
            return False
        now = self.now()
        session = self.sessions.get(parsed.session_id, lock=True)
        if (
            session is None
            or session.client != self.client
            or not session.is_open(now)
            or not hmac.compare_digest(session.token_hash, _hash(parsed.secret))
        ):
            return False
        self.sessions.save(session.revoked(RevokeReason.LOGOUT, now))
        self.unit_of_work.commit()
        logger.info("Session closed session_id=%s user_id=%s", session.id, session.user_id)
        return True


class ResolveBackofficeSession:
    def __init__(
        self,
        sessions: SessionRepository,
        user_repository: UserRepository,
        policy: Callable[[], SessionPolicy],
        now: Callable[[], datetime],
        unit_of_work: UnitOfWork,
    ) -> None:
        self.sessions = sessions
        self.user_repository = user_repository
        self.policy = policy
        self.now = now
        self.unit_of_work = unit_of_work

    def execute(self, token: str) -> User | None:
        """The active user behind a backoffice session cookie, or None.

        Why it exists:
            The backoffice keeps its session token in a cookie and checks it on
            every request (1.9c), so closing a session takes effect at once. The
            secret does not rotate: the cookie is httpOnly and limited to
            ``/backoffice``. With «Recuérdame» each use stretches the session;
            the last use is written at most once a minute, not on every request.
        """
        parsed = RefreshToken.parse(token)
        if parsed is None:
            return None
        now = self.now()
        session = self.sessions.get(parsed.session_id)
        if (
            session is None
            or session.client != SessionClient.BACKOFFICE
            or not session.is_open(now)
            or not hmac.compare_digest(session.token_hash, _hash(parsed.secret))
        ):
            return None
        user = self.user_repository.get_by_id(session.user_id)
        if user is None or not user.is_active:
            return None
        if now - session.last_used_at >= timedelta(seconds=BACKOFFICE_TOUCH_SECONDS):
            self.sessions.save(session.used(now, self.policy()))
            self.unit_of_work.commit()
        return user
