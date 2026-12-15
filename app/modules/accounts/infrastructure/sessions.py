"""The ``auth_sessions`` table (decision 25, B-067)."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import Boolean, ForeignKey, String, and_, delete, func, not_, or_, select, update
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.modules.accounts.domain.sessions import (
    AuthSession,
    RevokeReason,
    SessionClient,
    SessionFilters,
    SessionPage,
    SessionRepository,
    SessionRow,
)
from app.modules.accounts.infrastructure.models import UserModel
from app.shared.infrastructure.db.search import matches_text
from app.shared.infrastructure.db.base import Base
from app.shared.infrastructure.db.types import PreciseDateTime
from app.shared.infrastructure.db.unit_of_work import flush_changes


class AuthSessionModel(Base):
    __tablename__ = "auth_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    remember: Mapped[bool] = mapped_column(Boolean, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(PreciseDateTime, nullable=False)
    last_used_at: Mapped[datetime] = mapped_column(PreciseDateTime, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(PreciseDateTime, nullable=False, index=True)
    absolute_expires_at: Mapped[datetime] = mapped_column(PreciseDateTime, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(PreciseDateTime, nullable=True)
    revoked_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    previous_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rotated_at: Mapped[datetime | None] = mapped_column(PreciseDateTime, nullable=True)
    exchange_until: Mapped[datetime | None] = mapped_column(PreciseDateTime, nullable=True)
    exchange_code_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    client: Mapped[str] = mapped_column(String(16), nullable=False, server_default=SessionClient.API.value)


FIELDS = ("user_agent", "remember", "token_hash", "created_at", "last_used_at", "expires_at", "absolute_expires_at",
          "revoked_at", "previous_token_hash", "rotated_at", "exchange_until",
          "exchange_code_hash")


def _to_domain(model: AuthSessionModel) -> AuthSession:
    return AuthSession(
        id=UUID(model.id),
        user_id=UUID(model.user_id),
        revoked_reason=RevokeReason(model.revoked_reason) if model.revoked_reason else None,
        client=SessionClient(model.client),
        **{name: getattr(model, name) for name in FIELDS},
    )


def _fill(model: AuthSessionModel, session: AuthSession) -> None:
    for name in FIELDS:
        setattr(model, name, getattr(session, name))
    model.revoked_reason = session.revoked_reason.value if session.revoked_reason else None
    model.client = session.client.value


class SqlAlchemySessionRepository(SessionRepository):
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, auth_session: AuthSession) -> None:
        model = AuthSessionModel(id=str(auth_session.id), user_id=str(auth_session.user_id))
        _fill(model, auth_session)
        self.session.add(model)
        flush_changes(self.session)

    def get(self, session_id: UUID, *, lock: bool = False) -> AuthSession | None:
        statement = select(AuthSessionModel).where(AuthSessionModel.id == str(session_id))
        if lock:
            statement = statement.with_for_update()
        model = self.session.scalar(statement)
        return _to_domain(model) if model is not None else None

    def save(self, auth_session: AuthSession) -> None:
        model = self.session.get(AuthSessionModel, str(auth_session.id))
        if model is None:
            raise LookupError(f"Session {auth_session.id} does not exist")
        _fill(model, auth_session)
        flush_changes(self.session)

    def revoke_all(self, user_id: UUID, reason: RevokeReason, now: datetime, *, keep: UUID | None = None) -> int:
        conditions = [AuthSessionModel.user_id == str(user_id), AuthSessionModel.revoked_at.is_(None)]
        if keep is not None:
            conditions.append(AuthSessionModel.id != str(keep))
        result = self.session.execute(
            update(AuthSessionModel)
            .where(*conditions)
            .values(revoked_at=now, revoked_reason=reason.value)
            .execution_options(synchronize_session=False)
        )
        flush_changes(self.session)
        return result.rowcount

    def search(self, filters: SessionFilters, *, limit: int, offset: int) -> SessionPage:
        conditions = []
        if filters.user_id is not None:
            conditions.append(AuthSessionModel.user_id == str(filters.user_id))
        if filters.username:
            conditions.append(matches_text(UserModel.username, f"%{filters.username.strip()}%"))
        if filters.lower_roles is not None:
            visible = UserModel.role.in_(filters.lower_roles)
            if filters.own_user_id is not None:
                visible = or_(visible, UserModel.id == str(filters.own_user_id))
            conditions.append(visible)
        if filters.open_at is not None:
            conditions.append(_open(filters.open_at))
        if filters.closed_at is not None:
            conditions.append(not_(_open(filters.closed_at)))

        base = select(AuthSessionModel, UserModel.username, UserModel.role).join(
            UserModel, UserModel.id == AuthSessionModel.user_id
        ).where(*conditions)
        total = self.session.scalar(select(func.count()).select_from(base.subquery())) or 0
        rows = self.session.execute(
            base.order_by(AuthSessionModel.last_used_at.desc(), AuthSessionModel.id).limit(limit).offset(offset)
        ).all()
        return SessionPage([SessionRow(_to_domain(model), username, role) for model, username, role in rows], total)

    def purge(self, closed_before: datetime) -> int:
        result = self.session.execute(
            delete(AuthSessionModel)
            .where(
                or_(
                    AuthSessionModel.revoked_at < closed_before,
                    AuthSessionModel.expires_at < closed_before,
                    AuthSessionModel.exchange_until < closed_before,
                )
            )
            .execution_options(synchronize_session=False)
        )
        flush_changes(self.session)
        return result.rowcount


def _open(now: datetime):
    """Not revoked, not expired, and not an OIDC code that expired without its exchange."""
    return and_(
        AuthSessionModel.revoked_at.is_(None),
        AuthSessionModel.expires_at > now,
        or_(AuthSessionModel.exchange_until.is_(None), AuthSessionModel.exchange_until > now),
    )
