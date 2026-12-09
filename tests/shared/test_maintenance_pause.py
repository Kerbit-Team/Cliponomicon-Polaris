"""During maintenance (B-080) the worker pieces wait: no job, no orchestrator round, no publishing, no scaling or heartbeat."""

import threading

import pytest

from app.modules.orchestration.infrastructure.service import OrchestratorService
from app.shared.domain.workers import SupervisorConfig
from app.shared.infrastructure.messaging.jobs import JobRunner
from app.shared.infrastructure.messaging.relay import OutboxRelay, RelayConfig
from app.shared.infrastructure.workers.supervisor import Supervisor
from tests.fakes import FakeDistributedLock, FakeEventBus, FakeWorkerPool


class StopOnFirstWait(threading.Event):
    """A stop event that is set the first time a piece waits on it, so ``run`` makes one paused turn."""

    def __init__(self) -> None:
        super().__init__()
        self.waits = 0

    def wait(self, timeout=None) -> bool:
        self.waits += 1
        self.set()
        return True


def untouchable(*_args, **_kwargs):
    raise AssertionError("must not run during maintenance")


@pytest.mark.unit
def test_a_paused_job_runner_takes_no_job() -> None:
    bus, stop = FakeEventBus(), StopOnFirstWait()

    JobRunner(untouchable, bus, [], untouchable, lambda: 1, paused=lambda: True).run(stop)

    assert stop.waits == 1 and bus.state.filters == {}  # never fetched


@pytest.mark.unit
def test_a_paused_orchestrator_keeps_its_lock_but_moves_nothing() -> None:
    lock, stop = FakeDistributedLock(), StopOnFirstWait()
    service = OrchestratorService(
        untouchable, FakeEventBus(), lock, untouchable, untouchable, scheduler_factory=untouchable, paused=lambda: True
    )

    service.run(stop)

    assert stop.waits == 1


@pytest.mark.unit
def test_a_paused_relay_publishes_nothing() -> None:
    bus, stop = FakeEventBus(), StopOnFirstWait()

    OutboxRelay(untouchable, bus, FakeDistributedLock(), lambda: RelayConfig(), paused=lambda: True).run(stop)

    assert stop.waits == 1 and bus.state.streams_ready is False and bus.published == []


@pytest.mark.unit
def test_a_paused_supervisor_neither_scales_nor_beats_but_replaces_dead_children() -> None:
    pool, beats, told = FakeWorkerPool(), [], []
    pool.grow(2)
    pool.die()
    supervisor = Supervisor(
        pool, (), lambda: SupervisorConfig(min_processes=4), heartbeat=lambda beat, _before: beats.append(beat),
        announce=told.append, paused=lambda: True,
    )

    supervisor.round()

    assert pool.size() == 2 and beats == [] and told == []
