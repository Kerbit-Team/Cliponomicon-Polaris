from fastapi import Depends
from sqlalchemy.orm import Session

from app.modules.admin.infrastructure.events import (
    AdminEventRecorder,
    SqlAlchemyAdminEventRecorder,
)
from app.modules.admin.infrastructure.read_model import AdminReadModel, SqlAlchemyAdminReadModel
from app.modules.media.domain.operations import ProcessingQueueAdmin, WorkerEventLog
from app.modules.media.wiring import get_processing_queue_admin, get_worker_event_log
from app.shared.infrastructure.db.session import get_db


def get_admin_queue_inspector() -> ProcessingQueueAdmin:
    """The queue adapter of media; the dashboard also reads its ``summary``."""
    return get_processing_queue_admin()


def get_admin_read_model(
    db: Session = Depends(get_db),
    queue_inspector: ProcessingQueueAdmin = Depends(get_admin_queue_inspector),
    worker_event_log: WorkerEventLog = Depends(get_worker_event_log),
) -> AdminReadModel:
    return SqlAlchemyAdminReadModel(db, queue_inspector, worker_event_log)


def get_admin_event_recorder(
    db: Session = Depends(get_db),
) -> AdminEventRecorder:
    return SqlAlchemyAdminEventRecorder(db)
