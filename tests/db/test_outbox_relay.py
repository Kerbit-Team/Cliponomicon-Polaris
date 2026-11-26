import threading
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.bootstrap.messaging import MessagingSettings, relay_config
from app.shared.domain.events import DomainEvent, RecordsEvents
from app.shared.domain.messaging import PublishError, StreamLimits
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from app.shared.infrastructure.messaging.outbox import OUTBOX_SIGNAL, OutboxMessageModel, set_outbox_notifier
from app.shared.infrastructure.messaging.processed_messages import ProcessedMessageModel
from app.shared.infrastructure.messaging.relay import RELAY_LOCK, OutboxRelay, RelayConfig
from tests.fakes import FakeDistributedLock, FakeEventBus

NOW = datetime(2026, 11, 26, 12, 0, 0)


class Pinged(DomainEvent):
    event_type = "tests.thing.pinged"
    module = "tests"

    value: int


class Thing(RecordsEvents):
    pass


def _write(session_factory, *values: int) -> None:
    with session_factory() as session:
        unit_of_work = SqlAlchemyUnitOfWork(session)
        thing = Thing()
        for value in values:
            thing.record_event(Pinged(value=value))
        unit_of_work.track(thing)
        unit_of_work.commit()


def _relay(session_factory, bus, lock=None, config=None, **kwargs) -> OutboxRelay:
    bus.ensure_streams(StreamLimits())
    return OutboxRelay(
        session_factory, bus, lock or FakeDistributedLock(), lambda: config or RelayConfig(), now=lambda: NOW, **kwargs
    )


def _rows(read):
    return read(select(OutboxMessageModel).order_by(OutboxMessageModel.sequence))


class FlakyBus(FakeEventBus):
    """Refuses the messages whose value is in ``refuse``."""

    def __init__(self, refuse=()) -> None:
        super().__init__()
        self.refuse = set(refuse)

    def publish(self, subject, envelope) -> None:
        if envelope.data["value"] in self.refuse:
            raise PublishError("nats is down")
        super().publish(subject, envelope)


@pytest.mark.db
def test_the_relay_publishes_pending_rows_in_order_and_marks_them(session_factory, read) -> None:
    _write(session_factory, 1, 2)
    _write(session_factory, 3)
    bus = FakeEventBus()

    assert _relay(session_factory, bus, batch_size=2).publish_pending() == 3

    assert [(subject, envelope.data["value"]) for subject, envelope in bus.published] == [
        ("cliponomicon.events.tests.thing.pinged", 1),
        ("cliponomicon.events.tests.thing.pinged", 2),
        ("cliponomicon.events.tests.thing.pinged", 3),
    ]
    rows = _rows(read)
    assert all(row.published_at == NOW and row.attempts == 1 for row in rows)
    assert [envelope.id for _, envelope in bus.published] == [row.message_id for row in rows]
    assert _relay(session_factory, bus).publish_pending() == 0


@pytest.mark.db
def test_a_failure_stops_the_round_to_keep_the_order_and_is_retried(session_factory, read) -> None:
    _write(session_factory, 1, 2, 3)
    bus = FlakyBus(refuse={2})

    assert _relay(session_factory, bus).publish_pending() == 1
    first, second, third = _rows(read)
    assert first.published_at == NOW
    assert second.published_at is None and second.attempts == 1 and "nats is down" in second.last_error
    assert third.published_at is None and third.attempts == 0  # not tried: it would overtake the second

    bus.refuse.clear()
    assert _relay(session_factory, bus).publish_pending() == 2
    assert [envelope.data["value"] for _, envelope in bus.published] == [1, 2, 3]
    _, second, _ = _rows(read)
    assert second.attempts == 2 and second.last_error is None


@pytest.mark.db
def test_purge_removes_only_old_published_rows_and_old_notes(session_factory, read) -> None:
    _write(session_factory, 1, 2, 3)
    with session_factory() as session:
        old, recent, _pending = session.scalars(select(OutboxMessageModel).order_by(OutboxMessageModel.sequence)).all()
        old.published_at = NOW - timedelta(days=8)
        recent.published_at = NOW - timedelta(days=6)
        session.add_all(
            [
                ProcessedMessageModel(consumer="c", message_id="old", processed_at=NOW - timedelta(days=15)),
                ProcessedMessageModel(consumer="c", message_id="new", processed_at=NOW - timedelta(days=1)),
            ]
        )
        session.commit()
    relay = _relay(session_factory, FakeEventBus())

    assert relay.purge(RelayConfig(outbox_retention_days=0, processed_retention_days=0)) == (0, 0)
    assert relay.purge(RelayConfig(outbox_retention_days=7, processed_retention_days=14)) == (1, 1)

    assert [row.attempts for row in _rows(read)] == [0, 0]  # the recent one and the never published one
    assert [row.message_id for row in read(select(ProcessedMessageModel))] == ["new"]


class StopAfter(FakeEventBus):
    """Stops the relay after ``rounds`` waits, and remembers how long it was asked to wait."""

    def __init__(self, stop: threading.Event, rounds: int = 1, state=None) -> None:
        super().__init__(state)
        self.stop, self.rounds, self.waits = stop, rounds, []
        self.ensured: list = []

    def ensure_streams(self, limits) -> None:
        super().ensure_streams(limits)
        self.ensured.append(limits)

    def wait_for_signal(self, name, timeout_seconds) -> bool:
        self.waits.append((name, timeout_seconds))
        if len(self.waits) >= self.rounds:
            self.stop.set()
        return False


@pytest.mark.db
def test_the_active_relay_sets_up_the_streams_publishes_and_waits_for_the_signal(session_factory, read) -> None:
    _write(session_factory, 1)
    stop = threading.Event()
    bus = StopAfter(stop, rounds=2)
    limits = StreamLimits(events_max_age_days=3)
    lock = FakeDistributedLock()

    OutboxRelay(session_factory, bus, lock, lambda: RelayConfig(poll_seconds=2, limits=limits)).run(stop)

    assert bus.ensured == [limits]  # only again when the limits change
    assert [envelope.data["value"] for _, envelope in bus.published] == [1]
    assert bus.waits == [(OUTBOX_SIGNAL, 2), (OUTBOX_SIGNAL, 2)]
    assert lock.holders == {}  # released on the way out


@pytest.mark.db
def test_a_standby_relay_publishes_nothing_while_another_holds_the_lock(session_factory) -> None:
    _write(session_factory, 1)
    holders: dict = {}
    FakeDistributedLock(holders).acquire(RELAY_LOCK)
    stop = threading.Event()
    bus = StopAfter(stop)
    lock = FakeDistributedLock(holders)
    lock.acquire = lambda name, **_: stop.set() or None  # one look at the lock, then stop

    OutboxRelay(session_factory, bus, lock, lambda: RelayConfig(poll_seconds=0)).run(stop)

    assert bus.published == [] and bus.waits == []


@pytest.mark.db
def test_a_relay_that_loses_its_lock_stops_publishing(session_factory) -> None:
    stop = threading.Event()
    lock = FakeDistributedLock()
    taken = []

    def acquire(name, **_):
        if taken:
            stop.set()
            return None
        handle = FakeDistributedLock.acquire(lock, name)
        handle.lose()  # e.g. MySQL restarted
        taken.append(handle)
        return handle

    lock.acquire = acquire
    bus = StopAfter(stop, rounds=99)
    _write(session_factory, 1)

    OutboxRelay(session_factory, bus, lock, lambda: RelayConfig(poll_seconds=0)).run(stop)

    assert bus.published == [] and len(taken) == 1


@pytest.mark.db
def test_a_commit_with_events_signals_the_relay_and_a_failing_signal_is_harmless(session_factory) -> None:
    calls = []
    set_outbox_notifier(lambda: calls.append("signal"))
    try:
        _write(session_factory)  # no events: no signal
        _write(session_factory, 1)
        assert calls == ["signal"]

        def broken() -> None:
            raise RuntimeError("nats is down")

        set_outbox_notifier(broken)
        _write(session_factory, 2)  # the commit still succeeds
    finally:
        set_outbox_notifier(None)
    with session_factory() as session:
        assert len(session.scalars(select(OutboxMessageModel)).all()) == 2


@pytest.mark.db
def test_the_relay_reads_its_settings(configure) -> None:
    configure(
        MessagingSettings,
        relay_poll_seconds=10,
        outbox_retention_days=0,
        events_retention_days=3,
        events_max_size_mb=64,
    )

    config = relay_config()

    assert (config.poll_seconds, config.outbox_retention_days, config.processed_retention_days) == (10, 0, 14)
    assert config.limits == StreamLimits(
        events_max_age_days=3, events_max_bytes=64 * 1024 * 1024, jobs_max_bytes=1024 * 1024 * 1024
    )


@pytest.mark.unit
def test_the_relay_command_is_registered() -> None:
    from app.bootstrap.cli import build_parser

    args = build_parser().parse_args(["worker", "relay"])
    assert args.handler.__name__ == "run_relay_command"


