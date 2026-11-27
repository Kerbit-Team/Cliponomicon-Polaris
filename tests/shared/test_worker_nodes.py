"""The supervisor's heartbeat in ``worker_nodes`` and how a node's state is read (B-088)."""

import threading
from datetime import datetime, timedelta

import pytest

from app.shared.domain.workers import NodeState, SupervisorConfig, WorkerNode
from app.shared.infrastructure.workers.supervisor import Supervisor
from tests.fakes import FakeWorkerPool

T0 = datetime(2026, 11, 27, 10, 0, 0)


class Clocks:
    """A monotonic clock and a wall clock that move together."""

    def __init__(self) -> None:
        self.seconds = 0.0

    def monotonic(self) -> float:
        return self.seconds

    def wall(self) -> datetime:
        return T0 + timedelta(seconds=self.seconds)


def _supervisor(clocks, beats, config=SupervisorConfig(min_processes=2, max_processes=3), heartbeat=None):
    return Supervisor(
        FakeWorkerPool(),
        (),
        lambda: config,
        clock=clocks.monotonic,
        wall_clock=clocks.wall,
        node="host-abc123",
        hostname="host",
        heartbeat=heartbeat or (lambda beat, forget_before: beats.append((beat, forget_before))),
    )


@pytest.mark.unit
def test_the_supervisor_beats_every_heartbeat_and_asks_to_forget_old_nodes() -> None:
    clocks, beats = Clocks(), []
    supervisor = _supervisor(clocks, beats)

    supervisor.round()
    clocks.seconds = 9.9
    supervisor.round()
    assert len(beats) == 1
    clocks.seconds = 10
    supervisor.round()

    assert len(beats) == 2
    first, forget_before = beats[0]
    assert (first.node, first.hostname, first.processes, first.max_processes, first.stopped) == (
        "host-abc123", "host", 2, 3, False
    )
    assert forget_before == T0 - timedelta(hours=24)
    assert beats[1][0].at == T0 + timedelta(seconds=10)


@pytest.mark.unit
def test_the_last_beat_says_it_stopped_and_keeps_the_start_time() -> None:
    clocks, beats, stop = Clocks(), [], threading.Event()
    stop.set()
    supervisor = _supervisor(clocks, beats)

    supervisor.run(stop)

    assert [beat.stopped for beat, _ in beats] == [False, True]
    assert {beat.started_at for beat, _ in beats} == {T0}
    assert beats[-1][0].processes == 0  # the crew is gone


@pytest.mark.unit
def test_a_failed_heartbeat_does_not_stop_the_crew() -> None:
    clocks = Clocks()

    def broken(_beat, _forget_before):
        raise RuntimeError("db down")

    supervisor = _supervisor(clocks, [], heartbeat=broken)
    supervisor.round()
    clocks.seconds = 10
    supervisor.round()

    assert supervisor.pool.size() == 2


def _node(**changes) -> WorkerNode:
    values = dict(node="n", hostname="h", started_at=T0, last_seen_at=T0, stopped=False,
                  processes=1, busy=0, max_processes=3, memory_percent=None)
    return WorkerNode(**(values | changes))


@pytest.mark.unit
@pytest.mark.parametrize(
    ("seconds_since_beat", "stopped", "state"),
    [(30, False, NodeState.RUNNING), (30.1, False, NodeState.DOWN), (3600, True, NodeState.STOPPED)],
)
def test_a_node_without_heartbeat_is_down(seconds_since_beat, stopped, state) -> None:
    now = T0 + timedelta(seconds=seconds_since_beat)
    assert _node(stopped=stopped).state(now, down_after_seconds=30) is state
