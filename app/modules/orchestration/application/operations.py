"""What the backoffice reads and does with flows and scheduled tasks (step 1.6d, decision 23)."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime

from app.modules.orchestration.application.engine import Orchestrator
from app.modules.orchestration.application.errors import FlowNotFoundError
from app.modules.orchestration.application.scheduler import Scheduler
from app.modules.orchestration.domain.model import Flow, FlowStatus
from app.modules.orchestration.domain.ports import FlowRepository, ScheduleRepository
from app.modules.orchestration.domain.schedules import (
    MissedRun,
    ScheduleDefinition,
    next_run_after,
)
from app.shared.domain.actor import Actor
from app.shared.domain.audit import AuditEntry, AuditLog
from app.shared.domain.unit_of_work import UnitOfWork


@dataclass(frozen=True)
class FlowPage:
    items: list[Flow]
    total: int


class ListFlows:
    def __init__(self, repository: FlowRepository) -> None:
        self.repository = repository

    def execute(
        self,
        *,
        status: FlowStatus | None = None,
        flow_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> FlowPage:
        items, total = self.repository.find(
            status=status, flow_type=flow_type, limit=limit, offset=offset
        )
        return FlowPage(items=items, total=total)


class GetFlow:
    def __init__(self, repository: FlowRepository) -> None:
        self.repository = repository

    def execute(self, flow_id: str) -> Flow:
        flow = self.repository.get(flow_id)
        if flow is None:
            raise FlowNotFoundError(flow_id)
        return flow


class CountFlows:
    def __init__(self, repository: FlowRepository) -> None:
        self.repository = repository

    def execute(self) -> dict[FlowStatus, int]:
        return self.repository.count_by_status()


class ManageFlows:
    """«Cancelar», «Reintentar» and «Descartar»: each one audited and committed on its own.

    Why it exists:
        These are admin actions on shared work, so they leave an audit entry in
        the same transaction as the change. A retried flow sends its order
        through the outbox like the orchestrator does, so the API process
        never talks to the bus.
    """

    def __init__(
        self, orchestrator: Orchestrator, unit_of_work: UnitOfWork, audit_log: AuditLog
    ) -> None:
        self.orchestrator = orchestrator
        self.unit_of_work = unit_of_work
        self.audit_log = audit_log

    def cancel(self, flow_id: str, actor: Actor) -> Flow:
        return self._act("flow.cancel", self.orchestrator.cancel, flow_id, actor)

    def retry(self, flow_id: str, actor: Actor) -> Flow:
        return self._act("flow.retry", self.orchestrator.retry, flow_id, actor)

    def discard(self, flow_id: str, actor: Actor) -> Flow:
        return self._act("flow.discard", self.orchestrator.discard, flow_id, actor)

    def _act(
        self, action: str, move: Callable[[str], Flow], flow_id: str, actor: Actor
    ) -> Flow:
        try:
            flow = move(flow_id)
        except Exception:
            self.unit_of_work.rollback()
            raise
        self.audit_log.record(
            AuditEntry(
                actor_id=actor.id,
                actor_name=actor.display_name,
                action=action,
                entity_type="flow",
                entity_id=flow.id,
                metadata={"flow_type": flow.flow_type},
            )
        )
        self.unit_of_work.commit()
        return flow


@dataclass(frozen=True)
class ScheduledTask:
    name: str
    title: str
    flow: str
    cron: str
    missed: MissedRun
    next_run_at: datetime | None
    last_run_at: datetime | None
    last_flow_id: str | None
    last_flow_status: FlowStatus | None


class ListScheduledTasks:
    """Every declared task with its stored state (or its defaults, before the orchestrator first saw it)."""

    def __init__(
        self,
        definitions: Iterable[ScheduleDefinition],
        schedules: ScheduleRepository,
        flows: FlowRepository,
        now: Callable[[], datetime],
        timezone: Callable[[], str],
    ) -> None:
        self.definitions = list(definitions)
        self.schedules = schedules
        self.flows = flows
        self.now = now
        self.timezone = timezone

    def execute(self) -> list[ScheduledTask]:
        tasks = []
        for definition in self.definitions:
            schedule = self.schedules.get(definition.name)
            last_flow = (
                self.flows.get(schedule.last_flow_id)
                if schedule and schedule.last_flow_id
                else None
            )
            tasks.append(
                ScheduledTask(
                    name=definition.name,
                    title=definition.title,
                    flow=definition.flow,
                    cron=schedule.cron if schedule else definition.cron,
                    missed=schedule.missed if schedule else definition.missed,
                    next_run_at=schedule.next_run_at
                    if schedule
                    else next_run_after(definition.cron, self.now(), self.timezone()),
                    last_run_at=schedule.last_run_at if schedule else None,
                    last_flow_id=schedule.last_flow_id if schedule else None,
                    last_flow_status=last_flow.status if last_flow else None,
                )
            )
        return tasks


class ManageScheduledTasks:
    """Change a task's schedule or «Lanzar ahora», audited and committed."""

    def __init__(
        self, scheduler: Scheduler, unit_of_work: UnitOfWork, audit_log: AuditLog
    ) -> None:
        self.scheduler = scheduler
        self.unit_of_work = unit_of_work
        self.audit_log = audit_log

    def reschedule(self, name: str, cron: str, missed: MissedRun, actor: Actor) -> None:
        self._act(
            "schedule.change",
            lambda: self.scheduler.reschedule(name, cron, missed),
            name,
            actor,
            {"cron": cron, "missed": missed.value},
        )

    def run_now(self, name: str, actor: Actor) -> str:
        """Returns the id of the flow it started."""
        schedule = self._act(
            "schedule.run_now", lambda: self.scheduler.run_now(name), name, actor, {}
        )
        return schedule.last_flow_id

    def _act(self, action: str, move, name: str, actor: Actor, metadata: dict):
        try:
            result = move()
        except Exception:
            self.unit_of_work.rollback()
            raise
        self.audit_log.record(
            AuditEntry(
                actor_id=actor.id,
                actor_name=actor.display_name,
                action=action,
                entity_type="schedule",
                entity_id=name,
                metadata=metadata,
            )
        )
        self.unit_of_work.commit()
        return result
