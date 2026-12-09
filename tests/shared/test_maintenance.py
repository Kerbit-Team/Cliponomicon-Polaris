"""The maintenance watch (B-080): answers from memory kept fresh in the background; an unreadable mark is off."""

from datetime import datetime

import pytest

from app.shared.domain.maintenance import MaintenanceState, MaintenanceSwitch, MaintenanceUnavailableError
from app.shared.infrastructure.maintenance import MaintenanceWatch


class CountingSwitch(MaintenanceSwitch):
    def __init__(self) -> None:
        self.current: MaintenanceState | None = None
        self.reads = 0
        self.broken = False

    def state(self):
        self.reads += 1
        if self.broken:
            raise MaintenanceUnavailableError("down")
        return self.current

    def turn_on(self, state) -> None:
        self.current = state

    def turn_off(self) -> None:
        self.current = None


def watch(switch, started=None) -> MaintenanceWatch:
    return MaintenanceWatch(switch, start=(started.append if started is not None else lambda _loop: None))


ON = MaintenanceState(since=datetime(2026, 12, 8), reason="restore")


@pytest.mark.unit
def test_the_first_question_reads_the_mark_and_later_ones_answer_from_memory() -> None:
    switch, started = CountingSwitch(), []
    switch.turn_on(ON)
    seen = watch(switch, started)

    assert seen.is_on() is True and switch.reads == 1 and len(started) == 1
    switch.turn_off()
    assert seen.is_on() is True and switch.reads == 1  # until the loop reads again
    seen.refresh()
    assert seen.is_on() is False and len(started) == 1


@pytest.mark.unit
def test_the_background_loop_reads_the_mark_every_few_seconds() -> None:
    switch, naps = CountingSwitch(), []

    def nap(seconds: float) -> None:
        naps.append(seconds)
        if len(naps) == 3:
            raise StopIteration  # leaves the endless loop

    seen = MaintenanceWatch(switch, watch_seconds=2, sleep=nap, start=lambda loop: None)
    with pytest.raises(StopIteration):
        seen._loop()

    assert naps == [2, 2, 2] and switch.reads == 2


@pytest.mark.unit
def test_an_unreadable_mark_counts_as_off() -> None:
    switch = CountingSwitch()
    switch.turn_on(ON)
    seen = watch(switch)
    assert seen.is_on() is True

    switch.broken = True
    seen.refresh()
    assert seen.is_on() is False


@pytest.mark.unit
def test_a_mark_that_cannot_be_reached_is_an_error_of_its_own() -> None:
    from app.shared.infrastructure.maintenance import NatsMaintenanceSwitch

    class DownBus:
        def with_jetstream(self, work, timeout):
            raise TimeoutError("no NATS")

    switch = NatsMaintenanceSwitch(DownBus())
    for call in (switch.state, switch.turn_off, lambda: switch.turn_on(ON)):
        with pytest.raises(MaintenanceUnavailableError):
            call()


@pytest.mark.unit
def test_the_api_answers_503_during_maintenance_except_health_and_version(client, app) -> None:
    app.state.maintenance_on = lambda: True

    for path in ("/videos", "/backoffice", "/auth/me"):
        response = client.get(path)
        assert response.status_code == 503, path
        assert response.json() == {"detail": "En mantenimiento"}
        assert response.headers["Retry-After"] == "60"
    assert client.get("/health").status_code == 200
    assert client.get("/version").status_code == 200

    app.state.maintenance_on = lambda: False
    assert client.get("/nowhere").status_code == 404
