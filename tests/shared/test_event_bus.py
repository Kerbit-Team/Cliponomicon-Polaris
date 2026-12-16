import pytest
from nats.errors import TimeoutError as NatsTimeoutError

from app.shared.infrastructure.messaging.jetstream import JetStreamEventBus
from tests.fakes import FakeBusState, FakeEventBus, subject_matches
from tests.shared.bus_contract import check_event_bus_contract


@pytest.mark.unit
def test_the_fake_meets_the_bus_contract() -> None:
    state = FakeBusState()
    check_event_bus_contract(lambda: FakeEventBus(state), token="fake")


@pytest.mark.unit
def test_the_fake_reads_nats_wildcards() -> None:
    assert subject_matches("cliponomicon.events.>", "cliponomicon.events.videos.clip.created")
    assert not subject_matches("cliponomicon.events.>", "cliponomicon.events")
    assert subject_matches("a.*.c", "a.b.c") and not subject_matches("a.*.c", "a.b.d.c")


@pytest.mark.unit
def test_building_the_bus_needs_no_server() -> None:
    bus = JetStreamEventBus("nats://nobody.example.com:4222")
    bus.close()  # never connected: nothing to do


@pytest.mark.unit
@pytest.mark.parametrize("error", [NatsTimeoutError, TimeoutError])
def test_a_wait_without_messages_is_not_an_error(monkeypatch, error) -> None:
    """nats-py raises the plain TimeoutError when the time runs out between its two requests."""

    class Subscription:
        async def fetch(self, _batch, timeout):
            raise error

    class JetStream:
        async def pull_subscribe(self, *_args, **_kwargs):
            return Subscription()

    async def jetstream():
        return JetStream()

    bus = JetStreamEventBus("nats://nobody.example.com:4222")
    monkeypatch.setattr(bus, "_jetstream", jetstream)
    try:
        assert bus.fetch("worker", "cliponomicon.events.>", timeout_seconds=0.1) == []
    finally:
        bus.close()
