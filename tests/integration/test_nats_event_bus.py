import os
from uuid import uuid4

import pytest

from app.shared.infrastructure.messaging.jetstream import JetStreamEventBus
from tests.shared.bus_contract import check_event_bus_contract


@pytest.mark.integration
def test_jetstream_meets_the_bus_contract() -> None:
    url = os.getenv("NATS_INTEGRATION_URL")
    if not url:
        pytest.skip("Set NATS_INTEGRATION_URL to run NATS integration tests")
    token = uuid4().hex[:12]
    try:
        check_event_bus_contract(lambda: JetStreamEventBus(url), token=token)
    finally:
        _clean_up(url, token)


def _clean_up(url: str, token: str) -> None:
    """Remove this run's consumers and messages from the server."""
    bus = JetStreamEventBus(url)

    async def _remove() -> None:
        js = await bus._jetstream()
        for consumer in (f"a{token}", f"b{token}", f"c{token}", f"w{token}"):
            for stream in ("EVENTS", "JOBS"):
                try:
                    await js.delete_consumer(stream, consumer)
                except Exception:
                    pass
        await js.purge_stream("EVENTS", subject=f"cliponomicon.events.contract{token}.>")

    try:
        bus._call(_remove())
    finally:
        bus.close()
