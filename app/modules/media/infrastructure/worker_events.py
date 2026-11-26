from collections.abc import Callable
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import JSON, String, Text, func, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.modules.media.domain.operations import (
    NewWorkerEvent,
    WorkerEvent,
    WorkerEventFilters,
    WorkerEventLog,
    WorkerEventPage,
)
from app.shared.infrastructure.db.base import Base
from app.shared.infrastructure.db.types import PreciseDateTime, utc_now
from app.shared.infrastructure.db.unit_of_work import flush_changes
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)


class WorkerEventModel(Base):
    # Moved from the admin module in step 1.3c-3; same table.
    __tablename__ = "worker_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    event_type: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    level: Mapped[str] = mapped_column(String(20), nullable=False, server_default="info")
    message: Mapped[str] = mapped_column(Text, nullable=False)
    video_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    job_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    worker_name: Mapped[str] = mapped_column(String(120), nullable=False)
    metadata_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(PreciseDateTime, nullable=False, default=utc_now, index=True)


def _model(event: NewWorkerEvent) -> WorkerEventModel:
    return WorkerEventModel(
        event_type=event.event_type,
        level=event.level,
        message=event.message,
        video_id=str(event.video_id) if event.video_id is not None else None,
        job_id=event.job_id,
        worker_name=event.worker_name,
        metadata_json=event.metadata,
    )


def _event(model: WorkerEventModel) -> WorkerEvent:
    return WorkerEvent(
        id=model.id,
        event_type=model.event_type,
        level=model.level,
        message=model.message,
        video_id=UUID(model.video_id) if model.video_id else None,
        job_id=model.job_id,
        worker_name=model.worker_name,
        metadata=model.metadata_json,
        created_at=model.created_at,
    )


def _conditions(filters: WorkerEventFilters) -> list:
    conditions = []
    if filters.video_id is not None:
        conditions.append(WorkerEventModel.video_id == str(filters.video_id))
    if filters.job_id:
        conditions.append(WorkerEventModel.job_id == filters.job_id)
    if filters.level:
        conditions.append(WorkerEventModel.level == filters.level)
    if filters.event_type:
        conditions.append(WorkerEventModel.event_type == filters.event_type)
    if filters.worker_name:
        conditions.append(WorkerEventModel.worker_name == filters.worker_name)
    if filters.search:
        pattern = f"%{filters.search}%"
        conditions.append(WorkerEventModel.event_type.ilike(pattern) | WorkerEventModel.message.ilike(pattern))
    if filters.created_from is not None:
        conditions.append(WorkerEventModel.created_at >= filters.created_from)
    if filters.created_to is not None:
        conditions.append(WorkerEventModel.created_at <= filters.created_to)
    return conditions


class SqlAlchemyWorkerEventLog(WorkerEventLog):
    def __init__(self, session: Session) -> None:
        self.session = session

    def record(self, event: NewWorkerEvent) -> None:
        self.session.add(_model(event))
        flush_changes(self.session)

    def list(self, filters: WorkerEventFilters, *, limit: int, offset: int) -> WorkerEventPage:
        conditions = _conditions(filters)
        total = self.session.scalar(select(func.count()).select_from(WorkerEventModel).where(*conditions)) or 0
        statement = (
            select(WorkerEventModel)
            .where(*conditions)
            .order_by(WorkerEventModel.created_at.desc(), WorkerEventModel.id)
            .limit(limit)
            .offset(offset)
        )
        return WorkerEventPage(items=[_event(model) for model in self.session.scalars(statement)], total=total)

    def get(self, event_id: str) -> WorkerEvent | None:
        model = self.session.get(WorkerEventModel, event_id)
        return _event(model) if model is not None else None


def record_worker_event_safely(event: NewWorkerEvent, session_factory: Callable[[], Session]) -> None:
    """Save one event in a session of its own and never fail.

    Why it exists:
        The worker reports what it does while it processes a clip. Losing an
        event must not break the processing, so errors are only logged.
    """
    try:
        with session_factory() as session:
            session.add(_model(event))
            session.commit()
    except Exception:
        logger.exception("Failed to record worker event event_type=%s", event.event_type)
