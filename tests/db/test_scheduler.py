from datetime import datetime, timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.modules.orchestration.application.engine import Orchestrator
from app.modules.orchestration.application.purge_flows import PurgeOldFlows
from app.modules.orchestration.application.scheduler import Scheduler
from app.modules.orchestration.domain.flows import FlowDefinition, StepDefinition
from app.modules.orchestration.domain.model import (
    Flow,
    FlowStatus,
    FlowStep,
    RetryPolicy,
    StepStatus,
)
from app.modules.orchestration.domain.schedules import (
    Frequency,
    InvalidCronError,
    SimpleSchedule,
    describe_cron,
    from_cron,
    to_cron,
    MissedRun,
    ScheduleDefinition,
    check_cron,
    next_run_after,
)
from app.modules.orchestration.infrastructure.models import FlowModel, FlowStepModel
from app.modules.orchestration.infrastructure.repository import (
    SqlAlchemyFlowRepository,
    SqlAlchemyScheduleRepository,
)
from app.modules.orchestration.infrastructure.service import OrchestratorService
from app.shared.domain.events import JobOrder
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from app.shared.infrastructure.messaging.outbox import (
    OutboxMessageModel,
    SqlAlchemyOutbox,
)

START = datetime(2026, 11, 26, 12, 0, 0)  # naive UTC, like the database


class Nightly(JobOrder):
    job_type = "tests.nightly.run"
    module = "tests"


FLOW = FlowDefinition(
    name="tests.nightly", steps=(StepDefinition("run", lambda context, attempt: Nightly()),)
)


def _task(
    missed: MissedRun = MissedRun.RUN_ON_START, cron: str = "30 3 * * *"
) -> ScheduleDefinition:
    return ScheduleDefinition(
        name="tests.nightly", title="Nightly", flow=FLOW.name, cron=cron, missed=missed
    )


class Clock:
    def __init__(self) -> None:
        self.value = START

    def __call__(self) -> datetime:
        return self.value


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def scheduler_for(clock):
    def make(
        session, task: ScheduleDefinition | None = None, timezone: str = "UTC"
    ) -> Scheduler:
        engine = Orchestrator(
            [FLOW],
            SqlAlchemyFlowRepository(session),
            SqlAlchemyOutbox(session),
            lambda: RetryPolicy(),
            clock,
        )
        return Scheduler(
            [task or _task()],
            SqlAlchemyScheduleRepository(session),
            engine,
            clock,
            lambda: timezone,
        )

    return make


def _call(session_factory, scheduler_for, method: str, **options) -> int:
    with session_factory() as session:
        done = getattr(scheduler_for(session, **options), method)()
        session.commit()
        return done


def _schedule(session_factory):
    with session_factory() as session:
        return SqlAlchemyScheduleRepository(session).get("tests.nightly")


def _orders(read) -> list[str]:
    return [row.message_type for row in read(select(OutboxMessageModel))]


@pytest.mark.unit
def test_cron_times_are_read_in_the_instance_timezone() -> None:
    assert next_run_after("30 3 * * *", START, "UTC") == datetime(2026, 11, 27, 3, 30)
    assert next_run_after("30 3 * * *", START, "Europe/Madrid") == datetime(
        2026, 11, 27, 2, 30
    )  # winter, UTC+1
    assert next_run_after(
        "30 3 * * *", datetime(2026, 7, 1), "Europe/Madrid"
    ) == datetime(2026, 7, 1, 1, 30)  # UTC+2
    # 02:30 does not exist on 2026-03-29 in Madrid: it runs at the jump (03:00 local, 01:00 UTC).
    assert next_run_after(
        "30 2 * * *", datetime(2026, 3, 28, 12), "Europe/Madrid"
    ) == datetime(2026, 3, 29, 1, 0)


@pytest.mark.unit
def test_an_invalid_cron_is_refused() -> None:
    check_cron("0 */6 * * *")
    with pytest.raises(InvalidCronError):
        check_cron("61 * * * *")


@pytest.mark.db
def test_a_task_is_stored_on_first_sync_and_its_flow_starts_when_the_time_comes(
    session_factory, scheduler_for, clock, read
):
    assert _call(session_factory, scheduler_for, "sync") == 0
    schedule = _schedule(session_factory)
    assert (schedule.cron, schedule.missed, schedule.next_run_at) == (
        "30 3 * * *",
        MissedRun.RUN_ON_START,
        datetime(2026, 11, 27, 3, 30),
    )

    clock.value = datetime(2026, 11, 27, 3, 29, 59)
    assert _call(session_factory, scheduler_for, "tick") == 0
    clock.value = datetime(2026, 11, 27, 3, 30, 1)
    assert _call(session_factory, scheduler_for, "tick") == 1
    assert _call(session_factory, scheduler_for, "tick") == 0  # not twice

    schedule = _schedule(session_factory)
    assert schedule.last_run_at == clock.value and schedule.next_run_at == datetime(
        2026, 11, 28, 3, 30
    )
    with session_factory() as session:
        flow = SqlAlchemyFlowRepository(session).get(schedule.last_flow_id)
    assert flow.flow_type == "tests.nightly" and flow.context == {
        "scheduled_task": "tests.nightly"
    }
    assert _orders(read) == ["tests.nightly.run"]


@pytest.mark.db
@pytest.mark.parametrize(
    ("missed", "runs"), [(MissedRun.RUN_ON_START, 1), (MissedRun.SKIP, 0)]
)
def test_missed_times_run_once_or_are_skipped(
    session_factory, scheduler_for, clock, read, missed, runs
):
    _call(session_factory, scheduler_for, "sync", task=_task(missed))
    clock.value = datetime(2026, 11, 30, 9, 0)  # off for three nights

    assert _call(session_factory, scheduler_for, "sync", task=_task(missed)) == runs

    assert len(_orders(read)) == runs
    assert _schedule(session_factory).next_run_at == datetime(2026, 12, 1, 3, 30)


@pytest.mark.db
def test_a_time_due_a_moment_ago_is_on_time_not_missed(
    session_factory, scheduler_for, clock, read
):
    _call(session_factory, scheduler_for, "sync", task=_task(MissedRun.SKIP))
    clock.value = datetime(
        2026, 11, 27, 3, 30, 20
    )  # the orchestrator took over just after the time

    assert (
        _call(session_factory, scheduler_for, "sync", task=_task(MissedRun.SKIP)) == 0
    )
    assert (
        _call(session_factory, scheduler_for, "tick", task=_task(MissedRun.SKIP)) == 1
    )


@pytest.mark.db
def test_a_task_needs_a_declared_flow(session) -> None:
    engine = Orchestrator(
        [],
        SqlAlchemyFlowRepository(session),
        SqlAlchemyOutbox(session),
        lambda: RetryPolicy(),
        datetime.now,
    )
    with pytest.raises(ValueError, match="unknown flow"):
        Scheduler(
            [_task()],
            SqlAlchemyScheduleRepository(session),
            engine,
            datetime.now,
            lambda: "UTC",
        )


def _stored_flow(
    session, status: FlowStatus, *, finished_days_ago: int | None, updated_days_ago: int
) -> str:
    flow = Flow(
        id=f"{status.value}-{finished_days_ago}-{updated_days_ago}",
        flow_type="tests.nightly",
        status=status,
        correlation_id="c",
        trigger_message_id=None,
        context={},
        created_at=START - timedelta(days=90),
        updated_at=START - timedelta(days=updated_days_ago),
        finished_at=START - timedelta(days=finished_days_ago)
        if finished_days_ago is not None
        else None,
        steps=[
            FlowStep(
                id=f"s-{status.value}-{finished_days_ago}-{updated_days_ago}",
                position=0,
                name="run",
                status=StepStatus.SUCCEEDED,
            )
        ],
    )
    SqlAlchemyFlowRepository(session).add(flow)
    return flow.id


@pytest.mark.db
def test_the_purge_forgets_old_finished_and_dead_flows_only(session_factory, read):
    with session_factory() as session:
        keep = [
            _stored_flow(
                session, FlowStatus.COMPLETED, finished_days_ago=5, updated_days_ago=5
            ),
            _stored_flow(
                session, FlowStatus.DEAD, finished_days_ago=None, updated_days_ago=5
            ),
            _stored_flow(
                session, FlowStatus.RUNNING, finished_days_ago=None, updated_days_ago=60
            ),
        ]
        _stored_flow(
            session, FlowStatus.COMPLETED, finished_days_ago=31, updated_days_ago=31
        )
        _stored_flow(
            session, FlowStatus.CANCELLED, finished_days_ago=40, updated_days_ago=40
        )
        _stored_flow(
            session, FlowStatus.DEAD, finished_days_ago=None, updated_days_ago=31
        )
        session.commit()

    with session_factory() as session:
        purge = PurgeOldFlows(
            SqlAlchemyFlowRepository(session),
            SqlAlchemyUnitOfWork(session),
            lambda: START,
            30,
            30,
        )
        assert purge.execute() == (2, 1)

    assert sorted(row.id for row in read(select(FlowModel))) == sorted(keep)
    assert len(read(select(FlowStepModel))) == 3  # the steps went with their flows


@pytest.mark.db
def test_zero_days_keeps_flows_forever(session_factory, read):
    with session_factory() as session:
        _stored_flow(
            session, FlowStatus.COMPLETED, finished_days_ago=400, updated_days_ago=400
        )
        _stored_flow(
            session, FlowStatus.DEAD, finished_days_ago=None, updated_days_ago=400
        )
        session.commit()
        assert PurgeOldFlows(
            SqlAlchemyFlowRepository(session),
            SqlAlchemyUnitOfWork(session),
            lambda: START,
            0,
            0,
        ).execute() == (0, 0)
    assert len(read(select(FlowModel))) == 2


@pytest.mark.db
def test_the_timezone_setting_must_be_a_known_zone(configure) -> None:
    from app.modules.orchestration.public import OrchestrationSettings

    from app.modules.settings.public import read_settings

    configure(OrchestrationSettings, timezone="Europe/Madrid")
    assert read_settings(OrchestrationSettings).timezone == "Europe/Madrid"
    with pytest.raises(ValidationError):
        OrchestrationSettings(timezone="Mars/Olympus")


@pytest.mark.db
def test_the_orchestrator_syncs_schedules_when_it_takes_over_and_runs_them_each_round(
    session_factory, scheduler_for, clock, read
):
    import threading

    from app.shared.domain.messaging import StreamLimits
    from tests.fakes import FakeDistributedLock, FakeEventBus

    bus = FakeEventBus()
    bus.ensure_streams(StreamLimits())
    stop, rounds = threading.Event(), []

    def engine_factory(session):
        return Orchestrator(
            [FLOW],
            SqlAlchemyFlowRepository(session),
            SqlAlchemyOutbox(session),
            lambda: RetryPolicy(),
            clock,
        )

    def scheduler_factory(session, engine):
        return Scheduler(
            [_task()],
            SqlAlchemyScheduleRepository(session),
            engine,
            clock,
            lambda: "UTC",
        )

    service = OrchestratorService(
        session_factory,
        bus,
        FakeDistributedLock(),
        engine_factory,
        SqlAlchemyUnitOfWork,
        scheduler_factory=scheduler_factory,
    )
    original_round = service.round

    def counted_round() -> None:
        rounds.append(1)
        if len(rounds) == 2:
            clock.value = datetime(2026, 11, 27, 3, 30)
        original_round()
        if len(rounds) == 2:
            stop.set()

    service.round = counted_round
    service.run(stop)

    assert _schedule(session_factory).next_run_at == datetime(2026, 11, 28, 3, 30)
    assert _orders(read) == ["tests.nightly.run"]


@pytest.mark.unit
def test_the_purges_the_clipper_rebuild_the_carousel_and_the_backup_are_declared_nightly_tasks() -> None:
    from app.modules.orchestration.flows import FLOWS, SCHEDULES

    flows, (purge, sessions, links, clippers, carousel, backup, videos) = {flow.name for flow in FLOWS}, SCHEDULES
    assert (carousel.name, carousel.cron, carousel.missed) == ("discovery.carousel.daily", "0 0 * * *", MissedRun.RUN_ON_START)
    assert all(schedule.flow in flows for schedule in SCHEDULES)
    assert (clippers.name, clippers.cron, clippers.missed) == ("clippers.profiles.rebuild", "45 3 * * *", MissedRun.RUN_ON_START)
    assert (purge.cron, purge.missed) == ("30 3 * * *", MissedRun.RUN_ON_START)
    assert (sessions.name, sessions.cron, sessions.missed) == ("accounts.sessions.purge", "45 3 * * *", MissedRun.RUN_ON_START)
    assert (links.name, links.cron, links.missed) == ("access.links.purge", "15 4 * * *", MissedRun.RUN_ON_START)
    assert (backup.name, backup.cron, backup.missed) == ("backups.database", "30 3 * * *", MissedRun.RUN_ON_START)
    assert (videos.name, videos.cron, videos.missed) == ("backups.videos", "30 4 * * 0", MissedRun.RUN_ON_START)


# --- what people do from the backoffice (step 1.6d) -----------------------------


@pytest.mark.db
def test_a_new_schedule_takes_effect_from_now(session_factory, scheduler_for):
    _call(session_factory, scheduler_for, "sync")
    with session_factory() as session:
        scheduler_for(session).reschedule("tests.nightly", "15 */6 * * *", MissedRun.SKIP)
        session.commit()

    schedule = _schedule(session_factory)
    assert (schedule.cron, schedule.missed, schedule.next_run_at) == (
        "15 */6 * * *",
        MissedRun.SKIP,
        datetime(2026, 11, 26, 12, 15),
    )


@pytest.mark.db
def test_rescheduling_refuses_bad_crons_and_unknown_tasks(session_factory, scheduler_for):
    from app.modules.orchestration.application.errors import ScheduleNotFoundError

    with session_factory() as session:
        scheduler = scheduler_for(session)
        with pytest.raises(InvalidCronError):
            scheduler.reschedule("tests.nightly", "99 * * * *", MissedRun.SKIP)
        with pytest.raises(ScheduleNotFoundError):
            scheduler.reschedule("nope", "0 * * * *", MissedRun.SKIP)
        with pytest.raises(ScheduleNotFoundError):
            scheduler.run_now("nope")


@pytest.mark.db
@pytest.mark.parametrize("synced_first", [True, False])
def test_run_now_starts_the_flow_and_keeps_the_next_time(session_factory, scheduler_for, read, synced_first):
    if synced_first:
        _call(session_factory, scheduler_for, "sync")

    with session_factory() as session:
        scheduler_for(session).run_now("tests.nightly")
        session.commit()

    schedule = _schedule(session_factory)
    assert schedule.last_run_at == START and schedule.last_flow_id is not None
    assert schedule.next_run_at == datetime(2026, 11, 27, 3, 30)
    assert _orders(read) == ["tests.nightly.run"]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("simple", "cron", "words"),
    [
        (SimpleSchedule(Frequency.DAILY, hour=3, minute=30), "30 3 * * *", "Cada día a las 03:30"),
        (SimpleSchedule(Frequency.EVERY_HOURS, minute=0, every_hours=6), "0 */6 * * *", "Cada 6 horas, en el minuto 0"),
        (SimpleSchedule(Frequency.EVERY_HOURS, minute=15, every_hours=1), "15 * * * *", "Cada hora, en el minuto 15"),
    ],
)
def test_simple_choices_turn_into_cron_and_back(simple, cron, words) -> None:
    assert to_cron(simple) == cron
    assert from_cron(cron) == simple
    assert describe_cron(cron) == words


@pytest.mark.unit
def test_other_crons_and_bad_choices() -> None:
    assert from_cron("0 3 * * 1").frequency == Frequency.OTHER
    assert describe_cron("0 3 * * 1") == "Programación propia (0 3 * * 1)"
    for bad in (
        SimpleSchedule(Frequency.DAILY, hour=24),
        SimpleSchedule(Frequency.DAILY, minute=60),
        SimpleSchedule(Frequency.EVERY_HOURS, every_hours=5),
        SimpleSchedule(Frequency.OTHER),
    ):
        with pytest.raises(InvalidCronError):
            to_cron(bad)

