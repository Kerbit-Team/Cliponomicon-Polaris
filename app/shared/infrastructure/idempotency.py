from collections.abc import Callable
from datetime import datetime
from uuid import uuid4

from sqlalchemy import DateTime, Executable, Integer, JSON, String, Text, UniqueConstraint, delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.shared.infrastructure.db.base import Base


class IdempotencyRecordModel(Base):
    __tablename__ = "idempotency_records"
    __table_args__ = (
        UniqueConstraint("scope", "user_id", "key", name="uq_idempotency_scope_user_key"),
    )

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid4()),
    )
    scope: Mapped[str] = mapped_column(String(100), nullable=False)
    # Index created by migration f2a6d9c8e1b3; declared here so Alembic does not try to drop it.
    user_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    key: Mapped[str] = mapped_column(String(255), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    response_status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    response_body: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.current_timestamp(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )


class IdempotencyRepository:
    """The key of each request that may be sent twice, saved apart from the request's own changes.

    Why it exists:
        The key must be visible to other requests before the work starts, so it
        cannot wait for the use case's commit. Each call opens and closes a
        session of its own: on the session of the request, saving the key also
        saved whatever the use case had pending (B-107). The records it returns
        are detached: to change one, pass it back here.
    """

    def __init__(self, session_factory: Callable[[], Session]) -> None:
        self.session_factory = session_factory

    def get(
        self,
        *,
        scope: str,
        user_id: str,
        key: str,
    ) -> IdempotencyRecordModel | None:
        statement = select(IdempotencyRecordModel).where(
            IdempotencyRecordModel.scope == scope,
            IdempotencyRecordModel.user_id == user_id,
            IdempotencyRecordModel.key == key,
        )
        with self.session_factory() as session:
            return session.scalar(statement)

    def start(
        self,
        *,
        scope: str,
        user_id: str,
        key: str,
        request_hash: str,
    ) -> tuple[IdempotencyRecordModel, bool]:
        """Reserve the key; returns its record and whether this call created it."""
        record = IdempotencyRecordModel(
            scope=scope,
            user_id=user_id,
            key=key,
            request_hash=request_hash,
            status="processing",
        )
        try:
            with self.session_factory() as session:
                session.add(record)
                session.commit()
                session.refresh(record)
                return record, True
        except IntegrityError:
            existing_record = self.get(scope=scope, user_id=user_id, key=key)
            if existing_record is None:
                raise
            return existing_record, False

    def complete(
        self,
        record: IdempotencyRecordModel,
        *,
        response_status_code: int,
        response_body: dict,
    ) -> None:
        self._save(
            record,
            status="completed",
            response_status_code=response_status_code,
            response_body=response_body,
            error_message=None,
        )

    def fail(self, record: IdempotencyRecordModel, error_message: str) -> None:
        self._save(record, status="failed", error_message=error_message)

    def delete(self, record: IdempotencyRecordModel) -> None:
        self._run(delete(IdempotencyRecordModel).where(IdempotencyRecordModel.id == record.id))

    def _save(self, record: IdempotencyRecordModel, **values: object) -> None:
        self._run(update(IdempotencyRecordModel).where(IdempotencyRecordModel.id == record.id).values(**values))

    def _run(self, statement: Executable) -> None:
        with self.session_factory() as session:
            session.execute(statement)
            session.commit()
