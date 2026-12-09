"""What every EventBus adapter must do; run against the fake (unit) and NATS (integration)."""

import time
from collections.abc import Callable

import pytest

from app.shared.domain.events import Envelope
from app.shared.domain.messaging import Backlog, EventBus, PublishError, StreamLimits


def _envelope(number: int) -> Envelope:
    return Envelope(
        source="cliponomicon/tests", type="tests.thing.pinged", dataversion=1, correlationid="chain-1", data={"n": number}
    )


def check_event_bus_contract(make_bus: Callable[[], EventBus], token: str, wait_seconds: float = 2) -> None:
    """``make_bus`` gives a new client of the same server; ``token`` keeps subjects and consumers apart between runs."""
    bus, other = make_bus(), make_bus()
    bus.ensure_streams(StreamLimits())
    bus.ensure_streams(StreamLimits())  # twice is fine

    events = f"cliponomicon.events.contract{token}"
    first, second = _envelope(1), _envelope(2)
    bus.publish(f"{events}.thing.pinged", first)
    bus.publish(f"{events}.thing.pinged", first)  # same id: kept once
    other.publish(f"{events}.other.happened", second)

    # Every consumer reads every event, in order.
    for consumer in (f"a{token}", f"b{token}"):
        got = bus.fetch(consumer, f"{events}.>", timeout_seconds=wait_seconds)
        assert [message.envelope.data for message in got] == [{"n": 1}, {"n": 2}]
        assert got[0].envelope == first
        for message in got:
            message.ack()
        assert bus.fetch(consumer, f"{events}.>", timeout_seconds=0.5) == []

    # A filter only sees its subjects; an unacked message comes back after retry.
    [only] = other.fetch(f"c{token}", f"{events}.other.*", timeout_seconds=wait_seconds)
    assert only.envelope.data == {"n": 2}
    only.retry()
    [again] = other.fetch(f"c{token}", f"{events}.other.*", timeout_seconds=wait_seconds)
    assert again.envelope.id == second.id
    again.ack()

    # A job goes to one consumer and leaves the queue when acked; «still on it» keeps it from coming back.
    jobs = f"cliponomicon.jobs.contract{token}.process"
    job = _envelope(3)
    bus.publish(jobs, job)
    [taken] = other.fetch(f"w{token}", jobs, timeout_seconds=wait_seconds, ack_wait_seconds=1)
    assert taken.envelope.id == job.id
    for _ in range(3):
        time.sleep(0.5)
        taken.in_progress()
    assert bus.fetch(f"w{token}", jobs, timeout_seconds=0.5, ack_wait_seconds=1) == []
    assert bus.stored_messages("JOBS") >= 1
    assert bus.backlog("JOBS", f"w{token}") == Backlog(waiting=0, in_flight=1)
    taken.ack()
    assert bus.backlog("JOBS", f"w{token}") == Backlog(waiting=0, in_flight=0)
    assert bus.backlog("JOBS", f"nobody{token}") is None
    assert bus.fetch(f"w{token}", jobs, timeout_seconds=0.5) == []

    # Purging a stream drops what it holds, also for a consumer that has not read it yet.
    bus.publish(jobs, _envelope(5))
    bus.purge("JOBS")
    assert bus.fetch(f"w{token}", jobs, timeout_seconds=0.5) == []
    assert bus.backlog("JOBS", f"w{token}") == Backlog(waiting=0, in_flight=0)

    with pytest.raises(PublishError):
        bus.publish(f"cliponomicon.nowhere.{token}", _envelope(4))

    # Signals wake a listener that is already waiting (sent earlier, they may be lost).
    name = f"contract{token}"
    assert bus.wait_for_signal(name, 0.2) is False
    other.signal(name)
    assert bus.wait_for_signal(name, wait_seconds) is True
    assert bus.wait_for_signal(name, 0.2) is False

    bus.close()
    other.close()
