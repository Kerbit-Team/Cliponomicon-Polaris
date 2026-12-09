import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.shared.domain.maintenance import MaintenanceState
from app.shared.infrastructure.maintenance import NatsMaintenanceSwitch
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


@pytest.mark.integration
def test_the_maintenance_mark_goes_on_and_off_in_a_key_value_bucket() -> None:
    url = os.getenv("NATS_INTEGRATION_URL")
    if not url:
        pytest.skip("Set NATS_INTEGRATION_URL to run NATS integration tests")
    bucket = f"maintenance{uuid4().hex[:12]}"  # never the real one: the server may be a running stack's
    bus = JetStreamEventBus(url)
    switch = NatsMaintenanceSwitch(bus, bucket=bucket)
    since = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
    try:
        assert switch.state() is None  # no bucket yet
        switch.turn_off()  # off while off is fine
        switch.turn_on(MaintenanceState(since=since, reason="app restore /backups/x"))
        assert switch.state() == MaintenanceState(since=since, reason="app restore /backups/x")
        switch.turn_off()
        assert switch.state() is None
    finally:
        async def _drop(js):
            await js.delete_key_value(bucket)

        bus.with_jetstream(_drop)
        bus.close()
