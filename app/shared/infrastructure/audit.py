from datetime import datetime
from uuid import uuid4

from sqlalchemy import JSON, String, func, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.shared.domain.audit import AuditEntry, AuditFilters, AuditLog, AuditPage, AuditRecord, AuditTrail
from app.shared.infrastructure.db.search import matches_text
from app.shared.infrastructure.db.base import Base
from app.shared.infrastructure.db.types import PreciseDateTime, utc_now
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
    created_at: Mapped[datetime] = mapped_column(PreciseDateTime, nullable=False, default=utc_now, index=True)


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


def _record(model: AuditEntryModel) -> AuditRecord:
    return AuditRecord(
        id=model.id,
        actor_id=model.actor_user_id,
        actor_name=model.actor_username,
        action=model.action,
        entity_type=model.entity_type,
        entity_id=model.entity_id,
        result=model.result,
        metadata=model.metadata_json,
        created_at=model.created_at,
    )


def _conditions(filters: AuditFilters) -> list:
    conditions = []
    if filters.search:
        pattern = f"%{filters.search}%"
        conditions.append(matches_text(AuditEntryModel.actor_username, pattern) | AuditEntryModel.entity_id.ilike(pattern))
    if filters.action:
        conditions.append(AuditEntryModel.action == filters.action)
    if filters.entity_type:
        conditions.append(AuditEntryModel.entity_type == filters.entity_type)
    if filters.result:
        conditions.append(AuditEntryModel.result == filters.result)
    return conditions


class SqlAlchemyAuditTrail(AuditTrail):
    def __init__(self, session: Session) -> None:
        self.session = session

    def list(self, filters: AuditFilters, *, limit: int, offset: int) -> AuditPage:
        conditions = _conditions(filters)
        total = self.session.scalar(select(func.count()).select_from(AuditEntryModel).where(*conditions)) or 0
        statement = (
            select(AuditEntryModel)
            .where(*conditions)
            .order_by(AuditEntryModel.created_at.desc(), AuditEntryModel.id)
            .limit(limit)
            .offset(offset)
        )
        return AuditPage(items=[_record(model) for model in self.session.scalars(statement)], total=total)

    def get(self, entry_id: str) -> AuditRecord | None:
        model = self.session.get(AuditEntryModel, entry_id)
        return _record(model) if model is not None else None
