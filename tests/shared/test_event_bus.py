import pytest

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
