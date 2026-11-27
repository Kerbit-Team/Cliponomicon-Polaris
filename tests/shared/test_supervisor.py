import threading

import pytest
from pydantic import ValidationError

from app.shared.domain.workers import SupervisorConfig
from app.shared.infrastructure.workers.supervisor import Piece, Supervisor
from tests.fakes import FakeWorkerPool


class Clock:
    def __init__(self) -> None:
        self.value = 0.0

    def __call__(self) -> float:
        return self.value


def _supervisor(pool, pieces=(), config=SupervisorConfig(min_processes=2, shutdown_grace_seconds=42), clock=None):
    return Supervisor(pool, pieces, lambda: config, check_seconds=0.01, restart_delay_seconds=5, clock=clock or Clock())


@pytest.mark.unit
def test_the_crew_is_kept_at_the_minimum_and_dead_children_are_replaced() -> None:
    pool = FakeWorkerPool()
    supervisor = _supervisor(pool)

    supervisor.round()
    assert pool.size() == 2
    pool.die()
    supervisor.round()

    assert pool.size() == 2 and pool.log == [("grow", 2), ("grow", 1)]


@pytest.mark.unit
def test_a_lower_minimum_shrinks_the_crew() -> None:
    pool, config = FakeWorkerPool(), {"value": SupervisorConfig(min_processes=3)}
    supervisor = Supervisor(pool, (), lambda: config["value"], check_seconds=0.01)
    supervisor.round()

    config["value"] = SupervisorConfig(min_processes=1)
    supervisor.round()

    assert pool.size() == 1 and pool.log[-1] == ("shrink", 2)


@pytest.mark.unit
def test_a_piece_that_ends_on_its_own_starts_again_after_a_while() -> None:
    clock, runs = Clock(), []
    crashed = threading.Event()

    def flaky(stop: threading.Event) -> None:
        runs.append(1)
        if len(runs) == 1:
            crashed.set()
            raise RuntimeError("bug")
        stop.wait()

    supervisor = _supervisor(FakeWorkerPool(), [Piece("flaky", flaky)], clock=clock)
    running = supervisor.pieces[0]
    supervisor._start(running)
    crashed.wait(2)
    running.thread.join(2)

    supervisor.round()  # notices it, waits
    clock.value = 4.9
    supervisor.round()
    assert len(runs) == 1
    clock.value = 5.0
    supervisor.round()

    running.thread.join(0.2)
    assert len(runs) == 2 and running.thread.is_alive()
    supervisor.shutdown()
    assert not running.thread.is_alive()


@pytest.mark.unit
def test_shutdown_stops_the_children_first_and_the_relay_last() -> None:
    order, stop = [], threading.Event()
    pool = FakeWorkerPool()
    original_stop = pool.stop
    pool.stop = lambda grace: (order.append(("children", grace)), original_stop(grace))

    def piece(name):
        def run(piece_stop: threading.Event) -> None:
            piece_stop.wait()
            order.append((name, None))

        return Piece(name, run)

    supervisor = _supervisor(pool, [piece("outbox_relay"), piece("orchestrator")])
    supervisor.check_seconds = 0.01
    timer = threading.Timer(0.2, stop.set)
    timer.start()

    supervisor.run(stop)

    assert order == [("children", 42), ("orchestrator", None), ("outbox_relay", None)]


@pytest.mark.unit
def test_the_automatic_maximum_leaves_a_core_free() -> None:
    assert SupervisorConfig().resolved_max(cores=8) == 7
    assert SupervisorConfig().resolved_max(cores=1) == 1
    assert SupervisorConfig(max_processes=3).resolved_max(cores=8) == 3
    assert SupervisorConfig(min_processes=4, max_processes=2).resolved_max(cores=8) == 4


@pytest.mark.db
def test_the_supervisor_settings_reach_its_config(configure) -> None:
    from app.bootstrap.workers import SupervisorSettings, supervisor_config

    configure(SupervisorSettings, min_processes=2, max_processes=4, idle_minutes=3, shutdown_grace_minutes=1, nice=0)

    config = supervisor_config()
    assert (config.min_processes, config.max_processes, config.idle_seconds) == (2, 4, 180)
    assert (config.shutdown_grace_seconds, config.nice) == (60, 0)
    with pytest.raises(ValidationError):
        SupervisorSettings(min_processes=3, max_processes=2)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("args", "handler"),
    [(["worker"], "run_supervisor_command"), (["worker", "relay"], "run_relay_command")],
)
def test_app_worker_runs_the_supervisor_and_pieces_stay_for_debugging(args, handler) -> None:
    from app.bootstrap.cli import build_parser

    assert build_parser().parse_args(args).handler.__name__ == handler


class BacklogFeed:
    def __init__(self, waiting=0) -> None:
        self.waiting = waiting
        self.down = False

    def __call__(self):
        from app.shared.domain.messaging import Backlog

        if self.down:
            raise TimeoutError("nats down")
        return Backlog(waiting=self.waiting, in_flight=0)


@pytest.mark.unit
def test_the_supervisor_grows_with_the_backlog_shrinks_when_idle_and_tells_about_it() -> None:
    clock, pool, feed, told = Clock(), FakeWorkerPool(), BacklogFeed(waiting=10), []
    config = SupervisorConfig(min_processes=1, max_processes=3, cooldown_seconds=15, idle_seconds=60)
    supervisor = Supervisor(pool, (), lambda: config, clock=clock, backlog=feed, announce=told.append, node="n1")

    supervisor.round()  # minimum
    pool.working = 1
    for _ in range(3):
        clock.value += 15
        supervisor.round()
    assert pool.size() == 3

    feed.waiting, pool.working = 0, 0
    clock.value += 15
    supervisor.round()  # idle starts
    clock.value += 60
    supervisor.round()

    assert pool.size() == 2
    assert [(e.processes_before, e.processes_after, e.reason) for e in told] == [
        (0, 1, "minimum"),
        (1, 2, "backlog"),
        (2, 3, "backlog"),
        (3, 2, "idle"),
    ]
    assert {e.node for e in told} == {"n1"}


@pytest.mark.unit
def test_without_nats_the_crew_keeps_its_size_and_a_failed_announcement_is_harmless() -> None:
    clock, pool, feed = Clock(), FakeWorkerPool(), BacklogFeed()
    config = SupervisorConfig(min_processes=2, max_processes=4, cooldown_seconds=0, idle_seconds=0)

    def broken(_event):
        raise RuntimeError("db down")

    supervisor = Supervisor(pool, (), lambda: config, clock=clock, backlog=feed, announce=broken)
    supervisor.round()
    feed.down = True
    clock.value += 100
    supervisor.round()

    assert pool.size() == 2


@pytest.mark.unit
def test_start_and_stop_are_announced() -> None:
    told, stop = [], threading.Event()
    stop.set()  # stops right after the first round
    supervisor = Supervisor(
        FakeWorkerPool(), (), lambda: SupervisorConfig(min_processes=2), announce=told.append, node="n1"
    )

    supervisor.run(stop)

    assert [event.event_type for event in told] == ["worker.scaled", "worker.started", "worker.stopped"]
    assert told[1].processes == 2
