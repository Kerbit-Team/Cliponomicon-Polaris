"""List, close and purge sessions (step 1.9c, B-067): from the API, the backoffice and the scheduled purge."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from app.modules.accounts.application.user_management import UserNotFoundError, UserPermissionError, load_target
from app.modules.accounts.domain.ports import UserRepository
from app.modules.accounts.domain.sessions import (
    AuthSession,
    RevokeReason,
    SessionFilters,
    SessionPage,
    SessionRepository,
)
from app.modules.accounts.domain.user import ROLE_RANKS, User, UserRole, can_manage_user
from app.shared.domain.audit import AuditEntry, AuditLog
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)

LIST_LIMIT = 200  # sessions of one user in the API; far more than anyone keeps open


class SessionNotFoundError(Exception):
    """No open session with that id that the actor may close."""


@dataclass(frozen=True)
class SessionsFound:
    page: SessionPage
    now: datetime  # the moment «open» was judged against, for the screen to show each state the same way


@dataclass(frozen=True)
class SessionView:
    session: AuthSession
    current: bool


def _audit(audit_log: AuditLog, actor: User, user_id: UUID, action: str, metadata: dict) -> None:
    audit_log.record(
        AuditEntry(
            actor_id=actor.id,
            actor_name=actor.username,
            action=action,
            entity_type="user",
            entity_id=str(user_id),
            metadata=metadata,
        )
    )


class ListOwnSessions:
    def __init__(self, sessions: SessionRepository, now: Callable[[], datetime]) -> None:
        self.sessions = sessions
        self.now = now

    def execute(self, user_id: UUID, current: UUID | None) -> list[SessionView]:
        """The open sessions of the user, most recently used first; ``current`` marks the one asking."""
        page = self.sessions.search(SessionFilters(user_id=user_id, open_at=self.now()), limit=LIST_LIMIT, offset=0)
        return [SessionView(row.session, row.session.id == current) for row in page.items]


class CloseOwnSessions:
    def __init__(self, sessions: SessionRepository, now: Callable[[], datetime], unit_of_work: UnitOfWork) -> None:
        self.sessions = sessions
        self.now = now
        self.unit_of_work = unit_of_work

    def one(self, user_id: UUID, session_id: UUID) -> None:
        """Raises ``SessionNotFoundError`` when it is not an open session of that user."""
        session = self.sessions.get(session_id, lock=True)
        now = self.now()
        if session is None or session.user_id != user_id or not session.is_live(now):
            raise SessionNotFoundError
        self.sessions.save(session.revoked(RevokeReason.CLOSED, now))
        self.unit_of_work.commit()

    def all(self, user_id: UUID, keep: UUID | None) -> int:
        closed = self.sessions.revoke_all(user_id, RevokeReason.CLOSED, self.now(), keep=keep)
        self.unit_of_work.commit()
        return closed


class ListUserSessions:
    def __init__(self, user_repository: UserRepository, sessions: SessionRepository, now: Callable[[], datetime]) -> None:
        self.user_repository = user_repository
        self.sessions = sessions
        self.now = now

    def execute(self, actor: User, user_id: UUID) -> list[AuthSession]:
        """Raises ``UserNotFoundError`` or ``UserPermissionError`` (the rank rules of ``/users``)."""
        load_target(self.user_repository, actor, user_id)
        page = self.sessions.search(SessionFilters(user_id=user_id, open_at=self.now()), limit=LIST_LIMIT, offset=0)
        return [row.session for row in page.items]


class CloseUserSessions:
    def __init__(
        self,
        user_repository: UserRepository,
        sessions: SessionRepository,
        now: Callable[[], datetime],
        unit_of_work: UnitOfWork,
        audit_log: AuditLog,
    ) -> None:
        self.user_repository = user_repository
        self.sessions = sessions
        self.now = now
        self.unit_of_work = unit_of_work
        self.audit_log = audit_log

    def execute(self, actor: User, user_id: UUID) -> int:
        """Close every session of a user, audited. Raises ``UserNotFoundError`` or ``UserPermissionError``."""
        target, is_self = load_target(self.user_repository, actor, user_id)
        reason = RevokeReason.CLOSED if is_self else RevokeReason.CLOSED_BY_ADMIN
        closed = self.sessions.revoke_all(target.id, reason, self.now())
        _audit(self.audit_log, actor, target.id, "user.sessions.close", {"username": target.username, "closed": closed})
        self.unit_of_work.commit()
        return closed


def _lower_roles(actor: User) -> tuple[str, ...]:
    return tuple(role.value for role in UserRole if ROLE_RANKS[role] < ROLE_RANKS[actor.role])


class SearchSessions:
    def __init__(self, sessions: SessionRepository, now: Callable[[], datetime]) -> None:
        self.sessions = sessions
        self.now = now

    def execute(
        self, actor: User, *, username: str | None, live: bool | None, limit: int, offset: int
    ) -> SessionsFound:
        """The «Sesiones» screen: the actor's own and those of lower ranks. ``live``: open, closed or both (None)."""
        now = self.now()
        page = self.sessions.search(
            SessionFilters(
                username=username or None,
                open_at=now if live is True else None,
                closed_at=now if live is False else None,
                own_user_id=actor.id,
                lower_roles=_lower_roles(actor),
            ),
            limit=limit,
            offset=offset,
        )
        return SessionsFound(page, now)


class CloseSession:
    def __init__(
        self,
        user_repository: UserRepository,
        sessions: SessionRepository,
        now: Callable[[], datetime],
        unit_of_work: UnitOfWork,
        audit_log: AuditLog,
    ) -> None:
        self.user_repository = user_repository
        self.sessions = sessions
        self.now = now
        self.unit_of_work = unit_of_work
        self.audit_log = audit_log

    def execute(self, actor: User, session_id: UUID) -> None:
        """Close one session from the backoffice: your own, or one of a lower rank (audited).

        Raises:
            SessionNotFoundError: no such open session.
            UserPermissionError: it belongs to someone of the actor's rank or above.
        """
        now = self.now()
        session = self.sessions.get(session_id, lock=True)
        if session is None or not session.is_live(now):
            raise SessionNotFoundError
        owner = self.user_repository.get_by_id(session.user_id)
        if owner is None:
            raise UserNotFoundError
        is_self = owner.id == actor.id
        if not is_self and not can_manage_user(actor.role, owner.role):
            raise UserPermissionError("Not allowed to manage that user")
        self.sessions.save(session.revoked(RevokeReason.CLOSED if is_self else RevokeReason.CLOSED_BY_ADMIN, now))
        if not is_self:
            _audit(
                self.audit_log, actor, owner.id, "user.session.close", {"username": owner.username, "session": str(session.id)}
            )
        self.unit_of_work.commit()


class PurgeClosedSessions:
    """Runs ``accounts.sessions.purge``: forget sessions closed long ago. 0 days keeps them forever."""

    def __init__(
        self,
        sessions: SessionRepository,
        unit_of_work: UnitOfWork,
        now: Callable[[], datetime],
        retention_days: int,
    ) -> None:
        self.sessions = sessions
        self.unit_of_work = unit_of_work
        self.now = now
        self.retention_days = retention_days

    def execute(self) -> int:
        if not self.retention_days:
            return 0
        purged = self.sessions.purge(self.now() - timedelta(days=self.retention_days))
        self.unit_of_work.commit()
        logger.info("Purged closed sessions count=%s", purged)
        return purged
