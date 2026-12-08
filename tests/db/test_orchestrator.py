from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.modules.orchestration.application.engine import NO_ANSWER_ERROR
from app.modules.orchestration.domain.flows import FlowDefinition, StepDefinition
from app.modules.orchestration.domain.model import FlowStatus, RetryPolicy, StepStatus
from app.modules.orchestration.infrastructure.repository import SqlAlchemyFlowRepository
from app.modules.orchestration.infrastructure.service import CONSUMER, OrchestratorService
from app.modules.orchestration.wiring import build_orchestrator
from app.modules.orchestration.application.engine import Orchestrator
from app.shared.domain.events import DomainEvent, Envelope, JobOrder
from app.shared.domain.jobs import JobFailed, JobRunning, JobSucceeded
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from app.shared.infrastructure.messaging.outbox import OutboxMessageModel, SqlAlchemyOutbox
from app.shared.infrastructure.messaging.processed_messages import ProcessedMessageModel

START = datetime(2026, 11, 26, 12, 0, 0)


class ThingHappened(DomainEvent):
    event_type = "tests.thing.happened"
    module = "tests"

    thing_id: str
    wanted: bool = True


class DoFirst(JobOrder):
    job_type = "tests.thing.first"
    module = "tests"

    thing_id: str


class DoSecond(JobOrder):
    job_type = "tests.thing.second"
    module = "tests"

    thing_id: str


FLOW = FlowDefinition(
    name="tests.thing",
    trigger=ThingHappened,
    context=lambda data: {"thing_id": data["thing_id"]} if data["wanted"] else None,
    steps=(
        StepDefinition("first", lambda context, attempt: DoFirst(thing_id=context["thing_id"])),
        StepDefinition("second", lambda context, attempt: DoSecond(thing_id=context["thing_id"])),
    ),
)


class Clock:
    def __init__(self) -> None:
        self.value = START

    def __call__(self) -> datetime:
        return self.value

    def advance(self, **delta) -> None:
        self.value += timedelta(**delta)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def engine_for(clock):
    def make(session, policy: RetryPolicy | None = None) -> Orchestrator:
        return Orchestrator(
            [FLOW], SqlAlchemyFlowRepository(session), SqlAlchemyOutbox(session), lambda: policy or RetryPolicy(), clock
        )

    return make


def _event(thing_id: str = "t-1", wanted: bool = True) -> Envelope:
    return Envelope.wrap(ThingHappened(thing_id=thing_id, wanted=wanted), correlation_id="chain-1")


def _result(job_id: str, *, error: str | None = None, permanent: bool = False) -> Envelope:
    if error is None:
        message = JobSucceeded(job_id=job_id, job_type="tests")
    else:
        message = JobFailed(job_id=job_id, job_type="tests", error=error, permanent=permanent)
    return Envelope.wrap(message, correlation_id="chain-1")


def _orders(read):
    return [row for row in read(select(OutboxMessageModel).order_by(OutboxMessageModel.sequence))]


def _handle(session_factory, engine_for, envelope, policy=None):
    with session_factory() as session:
        flows = engine_for(session, policy).handle(envelope)
        session.commit()
        return flows


def _tick(session_factory, engine_for, policy=None) -> int:
    with session_factory() as session:
        moved = engine_for(session, policy).tick()
        session.commit()
        return moved


def _flow(session_factory, flow_id):
    with session_factory() as session:
        return SqlAlchemyFlowRepository(session).get(flow_id)


@pytest.mark.db
def test_an_event_starts_its_flow_and_sends_the_first_order_in_the_same_transaction(session_factory, engine_for, read):
    trigger = _event()
    [flow] = _handle(session_factory, engine_for, trigger)

    stored = _flow(session_factory, flow.id)
    assert stored.status == FlowStatus.RUNNING and stored.context == {"thing_id": "t-1"}
    assert stored.correlation_id == "chain-1" and stored.trigger_message_id == trigger.id
    first, second = stored.steps
    assert (first.status, first.attempts, first.dispatched_at) == (StepStatus.DISPATCHED, 1, START)
    assert second.status == StepStatus.PENDING
    [order] = _orders(read)
    assert order.subject == "cliponomicon.jobs.tests.thing.first" and order.message_id == first.job_id
    assert order.envelope["correlationid"] == "chain-1" and order.envelope["causationid"] == trigger.id
    assert order.envelope["data"] == {"thing_id": "t-1"}


@pytest.mark.db
def test_an_event_the_flow_does_not_want_starts_nothing(session_factory, engine_for, read):
    assert _handle(session_factory, engine_for, _event(wanted=False)) == []
    assert _orders(read) == []


@pytest.mark.db
def test_each_success_sends_the_next_order_until_the_flow_completes(session_factory, engine_for, read, clock):
    [flow] = _handle(session_factory, engine_for, _event())
    first_job = _flow(session_factory, flow.id).steps[0].job_id

    clock.advance(seconds=3)
    _handle(session_factory, engine_for, _result(first_job))
    stored = _flow(session_factory, flow.id)
    assert stored.steps[0].status == StepStatus.SUCCEEDED and stored.steps[1].status == StepStatus.DISPATCHED
    assert [row.subject for row in _orders(read)][-1] == "cliponomicon.jobs.tests.thing.second"

    _handle(session_factory, engine_for, _result(stored.steps[1].job_id))
    stored = _flow(session_factory, flow.id)
    assert stored.status == FlowStatus.COMPLETED and stored.finished_at == clock.value
    assert len(_orders(read)) == 2


@pytest.mark.db
def test_a_temporary_failure_waits_and_retries_with_a_new_order(session_factory, engine_for, read, clock):
    [flow] = _handle(session_factory, engine_for, _event())
    old_job = _flow(session_factory, flow.id).steps[0].job_id

    _handle(session_factory, engine_for, _result(old_job, error="disk busy"))
    step = _flow(session_factory, flow.id).steps[0]
    assert (step.status, step.last_error, step.next_attempt_at) == (
        StepStatus.WAITING,
        "disk busy",
        START + timedelta(minutes=1),
    )

    clock.advance(seconds=59)
    assert _tick(session_factory, engine_for) == 0
    clock.advance(seconds=1)
    assert _tick(session_factory, engine_for) == 1
    step = _flow(session_factory, flow.id).steps[0]
    assert step.status == StepStatus.DISPATCHED and step.attempts == 2 and step.job_id != old_job
    orders = _orders(read)
    assert len(orders) == 2 and orders[1].message_id == step.job_id
    assert orders[1].envelope["correlationid"] == "chain-1"

    # The first order finishing late changes nothing: a newer one is out.
    _handle(session_factory, engine_for, _result(old_job))
    assert _flow(session_factory, flow.id).steps[0].status == StepStatus.DISPATCHED


@pytest.mark.db
def test_a_step_dies_when_retries_run_out_or_the_error_is_permanent(session_factory, engine_for, clock):
    policy = RetryPolicy(max_retries=1, retry_delays_minutes=(2,))
    [flow] = _handle(session_factory, engine_for, _event(), policy)
    _handle(session_factory, engine_for, _result(_flow(session_factory, flow.id).steps[0].job_id, error="e1"), policy)
    clock.advance(minutes=2)
    _tick(session_factory, engine_for, policy)
    _handle(session_factory, engine_for, _result(_flow(session_factory, flow.id).steps[0].job_id, error="e2"), policy)

    stored = _flow(session_factory, flow.id)
    assert stored.status == FlowStatus.DEAD
    assert (stored.steps[0].status, stored.steps[0].attempts, stored.steps[0].last_error) == (StepStatus.DEAD, 2, "e2")
    assert stored.steps[1].status == StepStatus.PENDING

    [other] = _handle(session_factory, engine_for, _event("t-2"))
    job = _flow(session_factory, other.id).steps[0].job_id
    _handle(session_factory, engine_for, _result(job, error="corrupt file", permanent=True))
    assert _flow(session_factory, other.id).status == FlowStatus.DEAD


@pytest.mark.db
def test_a_silent_step_counts_as_a_temporary_failure(session_factory, engine_for, clock):
    policy = RetryPolicy(step_timeout_minutes=10)
    [flow] = _handle(session_factory, engine_for, _event(), policy)

    clock.advance(minutes=9)
    assert _tick(session_factory, engine_for, policy) == 0
    clock.advance(minutes=1)
    assert _tick(session_factory, engine_for, policy) == 1

    step = _flow(session_factory, flow.id).steps[0]
    assert (step.status, step.last_error) == (StepStatus.WAITING, NO_ANSWER_ERROR)


@pytest.mark.db
def test_a_step_that_says_it_is_still_on_it_is_not_given_up(session_factory, engine_for, clock):
    policy = RetryPolicy(step_timeout_minutes=10)
    [flow] = _handle(session_factory, engine_for, _event(), policy)
    job_id = _flow(session_factory, flow.id).steps[0].job_id
    still_on_it = Envelope.wrap(JobRunning(job_id=job_id, job_type="tests"), correlation_id="chain-1")

    for _ in range(3):  # 30 minutes in all, three times the limit
        clock.advance(minutes=9)
        _handle(session_factory, engine_for, still_on_it, policy)
        assert _tick(session_factory, engine_for, policy) == 0

    clock.advance(minutes=10)  # then it goes quiet
    assert _tick(session_factory, engine_for, policy) == 1
    step = _flow(session_factory, flow.id).steps[0]
    assert (step.status, step.last_error) == (StepStatus.WAITING, NO_ANSWER_ERROR)


@pytest.mark.db
def test_a_late_still_on_it_of_an_old_order_changes_nothing(session_factory, engine_for, clock):
    policy = RetryPolicy(step_timeout_minutes=10)
    [flow] = _handle(session_factory, engine_for, _event(), policy)
    old_job = _flow(session_factory, flow.id).steps[0].job_id
    _handle(session_factory, engine_for, _result(old_job, error="boom"), policy)

    _handle(session_factory, engine_for, Envelope.wrap(JobRunning(job_id=old_job, job_type="tests"), correlation_id="c"), policy)

    step = _flow(session_factory, flow.id).steps[0]
    assert (step.status, step.alive_at) == (StepStatus.WAITING, None)


@pytest.mark.unit
def test_retry_waits_repeat_the_last_one() -> None:
    policy = RetryPolicy(retry_delays_minutes=(1, 5, 15))
    assert [policy.delay_minutes(number) for number in range(1, 6)] == [1, 5, 15, 15, 15]


@pytest.mark.unit
def test_a_flow_needs_steps_with_distinct_names() -> None:
    step = StepDefinition("a", lambda context, attempt: DoFirst(thing_id="x"))
    with pytest.raises(ValueError, match="no steps"):
        FlowDefinition(name="empty", steps=())
    with pytest.raises(ValueError, match="repeats"):
        FlowDefinition(name="twice", steps=(step, step))


class Delivered:
    def __init__(self, envelope: Envelope) -> None:
        self.envelope = envelope
        self.acked = 0
        self.retried: list[float] = []

    def ack(self) -> None:
        self.acked += 1

    def retry(self, delay_seconds: float = 0) -> None:
        self.retried.append(delay_seconds)


def _service(session_factory, engine_factory) -> OrchestratorService:
    return OrchestratorService(session_factory, bus=None, lock=None, engine_factory=engine_factory, unit_of_work_factory=SqlAlchemyUnitOfWork)


@pytest.mark.db
def test_the_service_handles_a_redelivered_event_once(session_factory, engine_for, read):
    service = _service(session_factory, engine_for)
    message = Delivered(_event())

    service._handle(message)
    service._handle(message)  # the bus delivers it again (e.g. the ack was lost)

    assert message.acked == 2 and message.retried == []
    with session_factory() as session:
        assert len(session.scalars(select(OutboxMessageModel)).all()) == 1
        [note] = session.scalars(select(ProcessedMessageModel)).all()
        assert (note.consumer, note.message_id) == (CONSUMER, message.envelope.id)


@pytest.mark.db
def test_the_service_undoes_everything_and_asks_again_when_handling_fails(session_factory, read):
    def broken(_session):
        raise RuntimeError("bug")

    message = Delivered(_event())
    _service(session_factory, broken)._handle(message)

    assert message.acked == 0 and message.retried == [5]
    assert read(select(ProcessedMessageModel)) == []


@pytest.mark.db
def test_the_retry_policy_comes_from_the_settings(configure) -> None:
    from app.modules.orchestration.public import OrchestrationSettings
    from app.modules.orchestration.wiring import retry_policy

    configure(OrchestrationSettings, max_retries=5, second_retry_minutes=7, step_timeout_minutes=30)

    assert retry_policy() == RetryPolicy(max_retries=5, retry_delays_minutes=(1, 7, 15), step_timeout_minutes=30)


@pytest.mark.db
def test_a_running_job_tells_the_orchestrator_three_times_within_its_silence_limit(configure) -> None:
    from app.bootstrap.messaging import job_alive_seconds
    from app.modules.orchestration.public import OrchestrationSettings

    configure(OrchestrationSettings, step_timeout_minutes=30)

    assert job_alive_seconds() == 600


@pytest.mark.db
def test_the_wiring_builds_an_engine_with_the_declared_flows(session) -> None:
    engine = build_orchestrator(session)
    assert isinstance(engine, Orchestrator)


@pytest.mark.unit
def test_the_orchestrator_command_is_registered() -> None:
    from app.bootstrap.cli import build_parser

    assert build_parser().parse_args(["worker", "orchestrator"]).handler.__name__ == "run_orchestrator_command"


@pytest.mark.db
def test_the_active_orchestrator_reads_events_from_the_bus_and_lets_go_when_it_loses_the_lock(
    session_factory, engine_for, read
):
    import threading

    from app.shared.domain.messaging import StreamLimits
    from tests.fakes import FakeDistributedLock, FakeEventBus

    bus = FakeEventBus()
    bus.ensure_streams(StreamLimits())
    trigger = _event()
    bus.publish(ThingHappened.subject(), trigger)
    lock = FakeDistributedLock()
    stop = threading.Event()
    rounds = []
    service = OrchestratorService(session_factory, bus, lock, engine_for, SqlAlchemyUnitOfWork, standby_seconds=0)
    original_round = service.round

    def counted_round() -> None:
        original_round()
        rounds.append(1)
        if len(rounds) == 1:
            next(iter(lock.holders.values())).lose()  # e.g. MySQL restarted
        else:
            stop.set()

    service.round = counted_round
    service.run(stop)

    assert len(rounds) == 2  # led, lost the lock, took it again
    [order] = _orders(read)
    assert order.envelope["causationid"] == trigger.id
    assert bus.fetch(CONSUMER, "cliponomicon.events.>") == []  # the event was acked


# --- what people do from the backoffice (step 1.6d) -----------------------------


def _act(session_factory, engine_for, action: str, flow_id: str):
    with session_factory() as session:
        flow = getattr(engine_for(session), action)(flow_id)
        session.commit()
        return flow


def _kill(session_factory, engine_for, flow_id: str) -> None:
    job = _flow(session_factory, flow_id).steps[0].job_id
    _handle(session_factory, engine_for, _result(job, error="corrupt", permanent=True))


@pytest.mark.db
def test_cancelling_a_running_flow_stops_it_and_ignores_its_late_result(session_factory, engine_for, read, clock):
    [flow] = _handle(session_factory, engine_for, _event())
    job = _flow(session_factory, flow.id).steps[0].job_id

    _act(session_factory, engine_for, "cancel", flow.id)
    _handle(session_factory, engine_for, _result(job))  # the job finished anyway

    stored = _flow(session_factory, flow.id)
    assert stored.status == FlowStatus.CANCELLED and stored.finished_at == clock.value
    assert [step.status for step in stored.steps] == [StepStatus.CANCELLED, StepStatus.CANCELLED]
    assert len(_orders(read)) == 1  # nothing else was sent
    clock.advance(hours=2)
    assert _tick(session_factory, engine_for) == 0  # nor by the watchdog


@pytest.mark.db
def test_retrying_a_dead_flow_sends_a_new_order_with_all_its_attempts(session_factory, engine_for, read):
    [flow] = _handle(session_factory, engine_for, _event())
    _kill(session_factory, engine_for, flow.id)

    _act(session_factory, engine_for, "retry", flow.id)

    stored = _flow(session_factory, flow.id)
    step = stored.steps[0]
    assert stored.status == FlowStatus.RUNNING and stored.finished_at is None
    assert (step.status, step.attempts) == (StepStatus.DISPATCHED, 1)
    orders = _orders(read)
    assert len(orders) == 2 and orders[1].message_id == step.job_id
    assert orders[1].envelope["correlationid"] == "chain-1"

    _handle(session_factory, engine_for, _result(step.job_id))
    assert _flow(session_factory, flow.id).steps[1].status == StepStatus.DISPATCHED  # and it goes on


@pytest.mark.db
def test_discarding_a_dead_flow_closes_it(session_factory, engine_for, clock):
    [flow] = _handle(session_factory, engine_for, _event())
    _kill(session_factory, engine_for, flow.id)

    _act(session_factory, engine_for, "discard", flow.id)

    stored = _flow(session_factory, flow.id)
    assert stored.status == FlowStatus.DISCARDED and stored.finished_at == clock.value
    assert [step.status for step in stored.steps] == [StepStatus.DISCARDED, StepStatus.DISCARDED]


@pytest.mark.db
def test_each_action_needs_the_right_state(session_factory, engine_for):
    from app.modules.orchestration.application.errors import FlowNotFoundError, FlowStateError

    [flow] = _handle(session_factory, engine_for, _event())
    for action in ("retry", "discard"):
        with pytest.raises(FlowStateError):
            _act(session_factory, engine_for, action, flow.id)
    _kill(session_factory, engine_for, flow.id)
    with pytest.raises(FlowStateError):
        _act(session_factory, engine_for, "cancel", flow.id)
    with pytest.raises(FlowNotFoundError):
        _act(session_factory, engine_for, "cancel", "nope")


@pytest.mark.db
def test_flows_are_listed_newest_first_and_counted_by_status(session_factory, engine_for, clock):
    [first] = _handle(session_factory, engine_for, _event("a"))
    clock.advance(seconds=1)
    [second] = _handle(session_factory, engine_for, _event("b"))
    _kill(session_factory, engine_for, first.id)

    with session_factory() as session:
        repository = SqlAlchemyFlowRepository(session)
        items, total = repository.find(limit=1)
        assert ([flow.id for flow in items], total) == ([second.id], 2)
        dead, dead_total = repository.find(status=FlowStatus.DEAD)
        assert ([flow.id for flow in dead], dead_total) == ([first.id], 1)
        assert repository.find(flow_type="other")[1] == 0
        counts = repository.count_by_status()
        assert (counts[FlowStatus.RUNNING], counts[FlowStatus.DEAD], counts[FlowStatus.COMPLETED]) == (1, 1, 0)


class OtherThingHappened(DomainEvent):
    event_type = "tests.other.happened"
    module = "tests"

    thing_id: str


class DoCounted(JobOrder):
    job_type = "tests.thing.counted"
    module = "tests"

    thing_id: str
    attempt: int
    last_attempt: bool


@pytest.mark.db
def test_each_order_knows_its_attempt_and_a_flow_may_start_from_several_events(session_factory, clock, read):
    counted = FlowDefinition(
        name="tests.counted",
        trigger=(ThingHappened, OtherThingHappened),
        context=lambda data: {"thing_id": data["thing_id"]},
        steps=(
            StepDefinition(
                "count",
                lambda context, attempt: DoCounted(
                    thing_id=context["thing_id"], attempt=attempt.number, last_attempt=attempt.last
                ),
            ),
        ),
    )
    policy = RetryPolicy(max_retries=1, retry_delays_minutes=(1,))

    def engine(session) -> Orchestrator:
        return Orchestrator([counted], SqlAlchemyFlowRepository(session), SqlAlchemyOutbox(session), lambda: policy, clock)

    with session_factory() as session:
        [flow] = engine(session).handle(_event("t-1"))
        [other] = engine(session).handle(Envelope.wrap(OtherThingHappened(thing_id="t-2"), correlation_id="chain-2"))
        session.commit()
    first_job = _flow(session_factory, flow.id).steps[0].job_id
    with session_factory() as session:
        engine(session).handle(_result(first_job, error="boom"))
        session.commit()
    clock.advance(minutes=1)
    with session_factory() as session:
        engine(session).tick()
        session.commit()

    data = [row.envelope["data"] for row in _orders(read) if row.message_type == "tests.thing.counted"]
    assert data == [
        {"thing_id": "t-1", "attempt": 1, "last_attempt": False},
        {"thing_id": "t-2", "attempt": 1, "last_attempt": False},
        {"thing_id": "t-1", "attempt": 2, "last_attempt": True},
    ]
    assert other.flow_type == "tests.counted"


@pytest.mark.db
def test_a_flow_with_one_running_per_context_ignores_a_second_start_until_it_ends(session_factory, clock, read):
    single = FlowDefinition(
        name="tests.single",
        trigger=ThingHappened,
        context=lambda data: {"thing_id": data["thing_id"]},
        steps=(StepDefinition("first", lambda context, attempt: DoFirst(thing_id=context["thing_id"])),),
        one_running_per_context=True,
    )

    def handle(envelope):
        with session_factory() as session:
            flows = Orchestrator(
                [single], SqlAlchemyFlowRepository(session), SqlAlchemyOutbox(session), RetryPolicy, clock
            ).handle(envelope)
            session.commit()
            return flows

    [first] = handle(_event("t-1"))
    assert handle(_event("t-1")) == []  # same context, still running
    assert len(handle(_event("t-2"))) == 1  # another context
    handle(_result(_flow(session_factory, first.id).steps[0].job_id))
    assert len(handle(_event("t-1"))) == 1  # the first one finished

    assert len([row for row in _orders(read) if row.message_type == "tests.thing.first"]) == 3
