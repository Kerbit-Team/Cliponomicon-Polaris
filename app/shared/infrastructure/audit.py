from datetime import datetime
from uuid import uuid4

from sqlalchemy import JSON, DateTime, String, func
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.shared.domain.audit import AuditEntry, AuditLog
from app.shared.infrastructure.db.base import Base
from app.shared.infrastructure.db.unit_of_work import flush_changes


class AuditEntryModel(Base):
    # The table keeps its old name: it was created by the admin module.
    __tablename__ = "admin_audit_entries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    actor_user_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    actor_username: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(80), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    result: Mapped[str] = mapped_column(String(20), nullable=False)
    metadata_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp(), index=True
    )


class SqlAlchemyAuditLog(AuditLog):
    """Adds the entry to the caller's session; the use case's commit saves it with the change."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def record(self, entry: AuditEntry) -> None:
        self.session.add(
            AuditEntryModel(
                actor_user_id=str(entry.actor_id),
                actor_username=entry.actor_name,
                action=entry.action,
                entity_type=entry.entity_type,
                entity_id=entry.entity_id,
                result=entry.result,
                metadata_json=entry.metadata or None,
            )
        )
        flush_changes(self.session)
