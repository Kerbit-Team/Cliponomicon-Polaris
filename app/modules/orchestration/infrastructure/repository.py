from datetime import datetime

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.orm import Session

from app.modules.orchestration.domain.model import Flow, FlowStatus, FlowStep, StepStatus
from app.modules.orchestration.domain.ports import FlowRepository, ScheduleRepository
from app.modules.orchestration.domain.schedules import MissedRun, Schedule
from app.modules.orchestration.infrastructure.models import FlowModel, FlowStepModel, ScheduleModel
from app.shared.infrastructure.db.unit_of_work import flush_changes

FINISHED = (FlowStatus.COMPLETED.value, FlowStatus.CANCELLED.value, FlowStatus.DISCARDED.value)
STEP_FIELDS = (
    "status", "attempts", "job_id", "next_attempt_at", "dispatched_at", "alive_at", "finished_at", "last_error"
)


def _to_domain(model: FlowModel) -> Flow:
    return Flow(
        id=model.id,
        flow_type=model.flow_type,
        status=FlowStatus(model.status),
        correlation_id=model.correlation_id,
        trigger_message_id=model.trigger_message_id,
        context=dict(model.context or {}),
        created_at=model.created_at,
        updated_at=model.updated_at,
        finished_at=model.finished_at,
        steps=[
            FlowStep(
                id=step.id,
                position=step.position,
                name=step.name,
                status=StepStatus(step.status),
                attempts=step.attempts,
                job_id=step.job_id,
                next_attempt_at=step.next_attempt_at,
                dispatched_at=step.dispatched_at,
                alive_at=step.alive_at,
                finished_at=step.finished_at,
                last_error=step.last_error,
            )
            for step in model.steps
        ],
    )


class SqlAlchemyFlowRepository(FlowRepository):
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, flow: Flow) -> None:
        self.session.add(
            FlowModel(
                id=flow.id,
                flow_type=flow.flow_type,
                status=flow.status.value,
                correlation_id=flow.correlation_id,
                trigger_message_id=flow.trigger_message_id,
                context=flow.context,
                created_at=flow.created_at,
                updated_at=flow.updated_at,
                finished_at=flow.finished_at,
                steps=[
                    FlowStepModel(id=step.id, position=step.position, name=step.name, status=step.status.value)
                    for step in flow.steps
                ],
            )
        )
        flush_changes(self.session)

    def save(self, flow: Flow) -> None:
        model = self.session.get(FlowModel, flow.id)
        if model is None:
            raise LookupError(f"Flow {flow.id} does not exist")
        model.status = flow.status.value
        model.context = flow.context
        model.updated_at = flow.updated_at
        model.finished_at = flow.finished_at
        steps = {step.id: step for step in model.steps}
        for step in flow.steps:
            stored = steps[step.id]
            for name in STEP_FIELDS:
                value = getattr(step, name)
                setattr(stored, name, value.value if name == "status" else value)
        flush_changes(self.session)

    def get(self, flow_id: str, *, lock: bool = False) -> Flow | None:
        if lock:
            # SELECT ... FOR UPDATE, then reload: what another transaction committed meanwhile is what we see.
            model = self.session.get(FlowModel, flow_id, with_for_update=True, populate_existing=True)
        else:
            model = self.session.get(FlowModel, flow_id)
        return _to_domain(model) if model is not None else None

    def find(
        self, *, status: FlowStatus | None = None, flow_type: str | None = None, limit: int = 50, offset: int = 0
    ) -> tuple[list[Flow], int]:
        conditions = []
        if status is not None:
            conditions.append(FlowModel.status == status.value)
        if flow_type:
            conditions.append(FlowModel.flow_type == flow_type)
        total = self.session.scalar(select(func.count()).select_from(FlowModel).where(*conditions)) or 0
        models = self.session.scalars(
            select(FlowModel).where(*conditions).order_by(FlowModel.created_at.desc()).limit(limit).offset(offset)
        ).all()
        return [_to_domain(model) for model in models], total

    def count_by_status(self) -> dict[FlowStatus, int]:
        rows = self.session.execute(select(FlowModel.status, func.count()).group_by(FlowModel.status)).all()
        counts = {status: 0 for status in FlowStatus}
        counts.update({FlowStatus(status): count for status, count in rows})
        return counts

    def has_running(self, flow_type: str, context: dict) -> bool:
        # Compared in Python: JSON equality is not portable in SQL, and running flows of one kind are few.
        contexts = self.session.scalars(
            select(FlowModel.context).where(
                FlowModel.flow_type == flow_type, FlowModel.status == FlowStatus.RUNNING.value
            )
        )
        return any(stored == context for stored in contexts)

    def find_by_job(self, job_id: str) -> Flow | None:
        flow_id = self.session.scalar(select(FlowStepModel.flow_id).where(FlowStepModel.job_id == job_id))
        return self.get(flow_id, lock=True) if flow_id is not None else None

    def due(self, now: datetime, dispatched_before: datetime) -> list[Flow]:
        flow_ids = self.session.scalars(
            select(FlowStepModel.flow_id)
            .join(FlowModel, FlowModel.id == FlowStepModel.flow_id)
            .where(
                FlowModel.status == FlowStatus.RUNNING.value,
                or_(
                    and_(FlowStepModel.status == StepStatus.WAITING.value, FlowStepModel.next_attempt_at <= now),
                    and_(
                        FlowStepModel.status == StepStatus.DISPATCHED.value,
                        func.coalesce(FlowStepModel.alive_at, FlowStepModel.dispatched_at) <= dispatched_before,
                    ),
                ),
            )
            .distinct()
        ).all()
        flows = [self.get(flow_id, lock=True) for flow_id in flow_ids]
        # Re-read under the lock: a person may have cancelled one meanwhile.
        return sorted(
            (flow for flow in flows if flow is not None and flow.status == FlowStatus.RUNNING),
            key=lambda flow: flow.created_at,
        )

    def purge(self, *, finished_before: datetime | None, dead_before: datetime | None) -> tuple[int, int]:
        finished = dead = 0
        # Steps go with their flow (ON DELETE CASCADE; SQLite in tests has foreign keys on).
        if finished_before is not None:
            finished = self.session.execute(
                delete(FlowModel).where(FlowModel.status.in_(FINISHED), FlowModel.finished_at < finished_before)
            ).rowcount
        if dead_before is not None:
            dead = self.session.execute(
                delete(FlowModel).where(FlowModel.status == FlowStatus.DEAD.value, FlowModel.updated_at < dead_before)
            ).rowcount
        flush_changes(self.session)
        return finished, dead


SCHEDULE_FIELDS = ("cron", "next_run_at", "last_run_at", "last_flow_id")


class SqlAlchemyScheduleRepository(ScheduleRepository):
    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, name: str) -> Schedule | None:
        model = self.session.get(ScheduleModel, name)
        if model is None:
            return None
        return Schedule(
            name=model.name,
            cron=model.cron,
            missed=MissedRun(model.missed),
            next_run_at=model.next_run_at,
            last_run_at=model.last_run_at,
            last_flow_id=model.last_flow_id,
        )

    def all(self) -> list[Schedule]:
        names = self.session.scalars(select(ScheduleModel.name).order_by(ScheduleModel.name)).all()
        return [schedule for schedule in (self.get(name) for name in names) if schedule is not None]

    def add(self, schedule: Schedule) -> None:
        model = ScheduleModel(name=schedule.name, missed=schedule.missed.value)
        for name in SCHEDULE_FIELDS:
            setattr(model, name, getattr(schedule, name))
        self.session.add(model)
        flush_changes(self.session)

    def save(self, schedule: Schedule) -> None:
        model = self.session.get(ScheduleModel, schedule.name)
        if model is None:
            raise LookupError(f"Schedule {schedule.name} does not exist")
        model.missed = schedule.missed.value
        for name in SCHEDULE_FIELDS:
            setattr(model, name, getattr(schedule, name))
        flush_changes(self.session)
