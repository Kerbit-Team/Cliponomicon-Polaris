from collections.abc import Callable, Iterable
from datetime import datetime, timedelta
from uuid import uuid4

from app.modules.orchestration.application.engine import Orchestrator
from app.modules.orchestration.application.errors import ScheduleNotFoundError
from app.modules.orchestration.domain.ports import ScheduleRepository
from app.modules.orchestration.domain.schedules import (
    InvalidCronError,
    MissedRun,
    Schedule,
    ScheduleDefinition,
    check_cron,
    next_run_after,
)
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)

# A run due this recently when the orchestrator takes over is not «missed»: it is just on time.
MISSED_GRACE = timedelta(minutes=1)


class Scheduler:
    """Starts the flow of each scheduled task when its time comes (decision 21, step 1.6c).

    Why it exists:
        It lives in the orchestrator, so only the active instance (the one
        with the lock) runs schedules and nothing runs twice. A run starts a
        normal flow, with retries and dead steps like any other, in the same
        transaction that moves the schedule to its next time. When the
        orchestrator takes over (``sync``), a time missed while it was off is
        run once or skipped, as the task says.
    """

    def __init__(
        self,
        definitions: Iterable[ScheduleDefinition],
        repository: ScheduleRepository,
        orchestrator: Orchestrator,
        now: Callable[[], datetime],
        timezone: Callable[[], str],
    ) -> None:
        self.definitions = {definition.name: definition for definition in definitions}
        for definition in self.definitions.values():
            if definition.flow not in orchestrator.definitions:
                raise ValueError(f"Scheduled task {definition.name} starts an unknown flow {definition.flow}")
        self.repository = repository
        self.orchestrator = orchestrator
        self.now = now
        self.timezone = timezone

    def sync(self) -> int:
        """On taking over: store new tasks and deal with missed times. Returns how many flows started."""
        now, started = self.now(), 0
        for definition in self.definitions.values():
            schedule = self.repository.get(definition.name)
            if schedule is None:
                schedule = Schedule(name=definition.name, cron=definition.cron, missed=definition.missed)
                schedule.next_run_at = self._next(schedule, now)
                self.repository.add(schedule)
                logger.info("Scheduled task stored task=%s next_run_at=%s", schedule.name, schedule.next_run_at)
                continue
            if schedule.next_run_at is None or schedule.next_run_at >= now - MISSED_GRACE:
                continue
            if schedule.missed == MissedRun.RUN_ON_START:
                logger.info("Running a missed scheduled task task=%s missed_at=%s", schedule.name, schedule.next_run_at)
                self._run(definition, schedule, now)
                started += 1
            else:
                schedule.next_run_at = self._next(schedule, now)
                logger.info("Skipped a missed scheduled task task=%s next_run_at=%s", schedule.name, schedule.next_run_at)
            self.repository.save(schedule)
        return started

    def tick(self) -> int:
        """Start the tasks whose time has come. Returns how many flows started."""
        now, started = self.now(), 0
        for definition in self.definitions.values():
            schedule = self.repository.get(definition.name)
            if schedule is None or schedule.next_run_at is None or schedule.next_run_at > now:
                continue
            self._run(definition, schedule, now)
            self.repository.save(schedule)
            started += 1
        return started

    # --- what people do from the backoffice (step 1.6d) -----------------------------

    def reschedule(self, name: str, cron: str, missed: MissedRun) -> Schedule:
        """Change when a task runs; the next time is worked out from now.

        Raises:
            ScheduleNotFoundError: no task with that name is declared.
            InvalidCronError: the cron is not valid.
        """
        definition = self._definition(name)
        check_cron(cron)
        schedule = self.repository.get(name)
        if schedule is None:
            schedule = Schedule(name=definition.name, cron=cron, missed=missed)
            schedule.next_run_at = self._next(schedule, self.now())
            self.repository.add(schedule)
        else:
            schedule.cron, schedule.missed = cron, missed
            schedule.next_run_at = self._next(schedule, self.now())
            self.repository.save(schedule)
        logger.info("Scheduled task changed task=%s cron=%s next_run_at=%s", name, cron, schedule.next_run_at)
        return schedule

    def run_now(self, name: str) -> Schedule:
        """«Lanzar ahora»: start the task's flow at once; its next scheduled time stays as it was.

        Raises:
            ScheduleNotFoundError: no task with that name is declared.
        """
        definition = self._definition(name)
        now = self.now()
        schedule = self.repository.get(name)
        is_new = schedule is None
        if is_new:
            schedule = Schedule(name=definition.name, cron=definition.cron, missed=definition.missed)
            schedule.next_run_at = self._next(schedule, now)
        upcoming = schedule.next_run_at
        self._run(definition, schedule, now)
        schedule.next_run_at = upcoming
        if is_new:
            self.repository.add(schedule)
        else:
            self.repository.save(schedule)
        return schedule

    def _definition(self, name: str) -> ScheduleDefinition:
        definition = self.definitions.get(name)
        if definition is None:
            raise ScheduleNotFoundError(name)
        return definition

    def _run(self, definition: ScheduleDefinition, schedule: Schedule, now: datetime) -> None:
        flow = self.orchestrator.start(
            definition.flow, {"scheduled_task": definition.name}, correlation_id=str(uuid4())
        )
        schedule.last_run_at, schedule.last_flow_id = now, flow.id
        schedule.next_run_at = self._next(schedule, now)
        logger.info("Scheduled task started task=%s flow_id=%s next_run_at=%s", schedule.name, flow.id, schedule.next_run_at)

    def _next(self, schedule: Schedule, now: datetime) -> datetime | None:
        try:
            return next_run_after(schedule.cron, now, self.timezone())
        except InvalidCronError:
            logger.error("A scheduled task has an invalid cron and will not run task=%s cron=%s", schedule.name, schedule.cron)
            return None
