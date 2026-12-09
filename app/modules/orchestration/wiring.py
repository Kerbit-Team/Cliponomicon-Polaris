import threading
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.modules.orchestration.application.engine import Orchestrator
from app.modules.orchestration.application.operations import (
    CountFlows,
    GetFlow,
    ListFlows,
    ListScheduledTasks,
    ManageFlows,
    ManageScheduledTasks,
)
from app.modules.orchestration.application.purge_flows import PurgeOldFlows
from app.modules.orchestration.application.scheduler import Scheduler
from app.modules.orchestration.domain.jobs import PurgeFlows
from app.modules.orchestration.domain.flows import FlowDefinition
from app.modules.orchestration.domain.model import RetryPolicy
from app.modules.orchestration.infrastructure.repository import SqlAlchemyFlowRepository, SqlAlchemyScheduleRepository
from app.modules.orchestration.public import OrchestrationSettings
from app.modules.settings.public import read_settings
from app.shared.domain.jobs import JobRoute
from app.shared.infrastructure.db.types import utc_now
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from app.shared.infrastructure.messaging.outbox import SqlAlchemyOutbox


def retry_policy() -> RetryPolicy:
    current = read_settings(OrchestrationSettings)
    return RetryPolicy(
        max_retries=current.max_retries,
        retry_delays_minutes=(current.first_retry_minutes, current.second_retry_minutes, current.third_retry_minutes),
        step_timeout_minutes=current.step_timeout_minutes,
    )


def build_orchestrator(session: Session, flows: Iterable[FlowDefinition] | None = None) -> Orchestrator:
    from app.modules.orchestration.flows import FLOWS

    return Orchestrator(
        FLOWS if flows is None else flows,
        SqlAlchemyFlowRepository(session),
        SqlAlchemyOutbox(session),
        retry_policy,
        utc_now,
    )


def build_scheduler(session: Session, orchestrator: Orchestrator) -> Scheduler:
    from app.modules.orchestration.flows import SCHEDULES

    return Scheduler(
        SCHEDULES,
        SqlAlchemyScheduleRepository(session),
        orchestrator,
        utc_now,
        lambda: read_settings(OrchestrationSettings).timezone,
    )


def _purge_flows(_order: PurgeFlows) -> None:
    from app.shared.infrastructure.db.session import SessionLocal

    current = read_settings(OrchestrationSettings)
    with SessionLocal() as session:
        PurgeOldFlows(
            SqlAlchemyFlowRepository(session),
            SqlAlchemyUnitOfWork(session),
            utc_now,
            finished_retention_days=current.finished_retention_days,
            dead_retention_days=current.dead_retention_days,
        ).execute()


# The orders orchestration runs (step 1.6c); app.bootstrap gives them to the job runner.
JOB_ROUTES = (JobRoute(PurgeFlows, _purge_flows),)


def orchestrator_service(bus, lock):
    """The orchestrator process on a bus and lock the caller owns (the supervisor shares them with the relay)."""
    from app.modules.orchestration.infrastructure.service import OrchestratorService
    from app.shared.infrastructure.db.session import SessionLocal
    from app.shared.wiring import maintenance_on

    return OrchestratorService(
        SessionLocal,
        bus,
        lock,
        build_orchestrator,
        SqlAlchemyUnitOfWork,
        scheduler_factory=build_scheduler,
        paused=maintenance_on,
    )


def run_orchestrator(stop: threading.Event) -> None:
    """``app worker orchestrator`` runs this until ``stop`` is set."""
    from app.shared.wiring import get_distributed_lock, get_event_bus

    bus = get_event_bus()
    try:
        orchestrator_service(bus, get_distributed_lock()).run(stop)
    finally:
        bus.close()


@dataclass(frozen=True)
class OrchestrationServices:
    list_flows: ListFlows
    get_flow: GetFlow
    count_flows: CountFlows
    manage_flows: ManageFlows
    list_tasks: ListScheduledTasks
    manage_tasks: ManageScheduledTasks


@contextmanager
def open_orchestration_services(session_factory: Callable[[], Session] | None = None) -> Iterator[OrchestrationServices]:
    """The backoffice's use cases on one session, closed at the end.

    Why it exists:
        Backoffice screens run outside ``Depends``; tests replace the whole helper.
    """
    from app.modules.orchestration.flows import SCHEDULES
    from app.shared.infrastructure.audit import SqlAlchemyAuditLog
    from app.shared.infrastructure.db.session import SessionLocal

    with (session_factory or SessionLocal)() as session:
        flows = SqlAlchemyFlowRepository(session)
        unit_of_work = SqlAlchemyUnitOfWork(session)
        audit_log = SqlAlchemyAuditLog(session)
        engine = build_orchestrator(session)
        yield OrchestrationServices(
            list_flows=ListFlows(flows),
            get_flow=GetFlow(flows),
            count_flows=CountFlows(flows),
            manage_flows=ManageFlows(engine, unit_of_work, audit_log),
            list_tasks=ListScheduledTasks(
                SCHEDULES,
                SqlAlchemyScheduleRepository(session),
                flows,
                utc_now,
                lambda: read_settings(OrchestrationSettings).timezone,
            ),
            manage_tasks=ManageScheduledTasks(build_scheduler(session, engine), unit_of_work, audit_log),
        )
