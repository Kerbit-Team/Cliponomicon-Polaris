from fastapi import Depends
from sqlalchemy.orm import Session

from app.modules.admin.infrastructure.events import (
    AdminEventRecorder,
    SqlAlchemyAdminEventRecorder,
)
from app.modules.admin.infrastructure.read_model import AdminReadModel, DashboardSources, SqlAlchemyAdminReadModel
from app.modules.media.domain.operations import WorkerEventLog
from app.modules.media.wiring import get_worker_event_log
from app.shared.infrastructure.db.session import get_db

def get_dashboard_sources(db: Session = Depends(get_db)) -> DashboardSources:
    from app.bootstrap.workers import node_down_after_seconds
    from app.modules.admin.infrastructure.health import redis_problem
    from app.modules.orchestration.domain.model import FlowStatus
    from app.modules.orchestration.flows.clip_processing import CLIP_PROCESSING
    from app.modules.orchestration.infrastructure.repository import SqlAlchemyFlowRepository
    from app.shared.domain.messaging import JOBS_STREAM
    from app.shared.domain.workers import NodeState
    from app.shared.infrastructure.db.types import utc_now
    from app.shared.infrastructure.workers.nodes import SqlAlchemyWorkerNodes
    from app.shared.wiring import get_event_bus
    from config.settings import settings

    def running_supervisors() -> int:
        now, down_after = utc_now(), node_down_after_seconds()
        return sum(node.state(now, down_after) == NodeState.RUNNING for node in SqlAlchemyWorkerNodes(db).list())

    return DashboardSources(
        queued_jobs=lambda: get_event_bus().stored_messages(JOBS_STREAM),
        dead_processing_flows=lambda: SqlAlchemyFlowRepository(db).find(
            status=FlowStatus.DEAD, flow_type=CLIP_PROCESSING.name, limit=1
        )[1],
        running_supervisors=running_supervisors,
        redis_problem=lambda: redis_problem(settings.redis_url),
    )


def get_admin_read_model(
    db: Session = Depends(get_db),
    sources: DashboardSources = Depends(get_dashboard_sources),
    worker_event_log: WorkerEventLog = Depends(get_worker_event_log),
) -> AdminReadModel:
    return SqlAlchemyAdminReadModel(db, sources, worker_event_log)


def get_admin_event_recorder(
    db: Session = Depends(get_db),
) -> AdminEventRecorder:
    return SqlAlchemyAdminEventRecorder(db)
