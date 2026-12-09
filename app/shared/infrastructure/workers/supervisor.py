"""The supervisor: the worker role in one process (step 1.7a, decisions 7 and 20)."""

import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.shared.domain.events import DomainEvent
from app.shared.domain.messaging import Backlog
from app.shared.domain.workers import (
    CrewState,
    NodeBeat,
    ScalingPolicy,
    SupervisorConfig,
    SystemResources,
    WorkerPool,
    WorkerScaled,
    WorkerStarted,
    WorkerStopped,
)
from app.shared.infrastructure.db.types import utc_now
from app.shared.infrastructure.logging import get_logger, set_worker_name

logger = get_logger(__name__)

CHECK_SECONDS = 1.0
RESTART_DELAY_SECONDS = 5.0
PIECE_STOP_SECONDS = 30.0


@dataclass(frozen=True)
class Piece:
    """A long-running part of the worker role run as a thread (the relay, the orchestrator)."""

    name: str
    run: Callable[[threading.Event], None]


@dataclass
class _RunningPiece:
    piece: Piece
    stop: threading.Event = field(default_factory=threading.Event)
    thread: threading.Thread | None = None
    restart_at: float | None = None


class Supervisor:
    """Keeps the pieces running and the crew of job runners at the right size.

    Why it exists:
        Decision 7: the ``worker`` role is one command. The relay and the
        orchestrator are light and already pick one active instance with their
        locks, so they run as threads here; jobs run in child processes
        (``WorkerPool``). A piece that ends on its own is started again; a
        child that dies is replaced. On shutdown the children go first, so the
        results they write reach the outbox; then the pieces in reverse order,
        so the relay is the last one and publishes what is left.

        Every ``heartbeat_seconds`` it notes itself in ``worker_nodes``
        (``heartbeat``) and, in the same call, asks to forget the nodes not
        seen within ``node_retention_seconds``; a last note says it stopped.
        A heartbeat that fails is only logged: the crew keeps working.
    """

    def __init__(
        self,
        pool: WorkerPool,
        pieces: Iterable[Piece],
        config: Callable[[], SupervisorConfig],
        *,
        check_seconds: float = CHECK_SECONDS,
        restart_delay_seconds: float = RESTART_DELAY_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        backlog: Callable[[], Backlog | None] = lambda: None,
        resources: SystemResources | None = None,
        announce: Callable[[DomainEvent], None] = lambda _event: None,
        node: str = "-",
        hostname: str = "-",
        heartbeat: Callable[[NodeBeat, datetime], None] = lambda _beat, _forget_before: None,
        wall_clock: Callable[[], datetime] = utc_now,
        paused: Callable[[], bool] = lambda: False,
    ) -> None:
        self.paused = paused
        self.hostname = hostname
        self.heartbeat = heartbeat
        self.wall_clock = wall_clock
        self.started_at: datetime | None = None
        self.last_beat_at: float | None = None
        self.backlog = backlog
        self.resources = resources
        self.announce = announce
        self.node = node
        self.policy = ScalingPolicy(clock)
        self.pool = pool
        self.pieces = [_RunningPiece(piece) for piece in pieces]
        self.config = config
        self.check_seconds = check_seconds
        self.restart_delay_seconds = restart_delay_seconds
        self.clock = clock

    def run(self, stop: threading.Event) -> None:
        self.started_at = self.wall_clock()
        logger.info("Supervisor started pieces=%s", ",".join(running.piece.name for running in self.pieces))
        for running in self.pieces:
            self._start(running)
        try:
            self.round()
        except Exception:
            logger.exception("The first supervisor round failed")
        self._tell(WorkerStarted(node=self.node, processes=self.pool.size()))
        try:
            while not stop.is_set():
                try:
                    self.round()
                except Exception:
                    logger.exception("A supervisor round failed; trying again")
                stop.wait(self.check_seconds)
        finally:
            self.shutdown()
            self._beat(self.config(), stopped=True)
            self._tell(WorkerStopped(node=self.node))
        logger.info("Supervisor stopped")

    def round(self) -> None:
        config = self.config()
        died = self.pool.reap()
        if died:
            # The dead are replaced at once: scaling decides on the crew that should be there.
            logger.warning("Replacing job runner processes that died count=%s", died)
            self.pool.grow(died)
        if self.paused():
            # Maintenance (B-080): no scaling and no heartbeat, which write to the database a restore is replacing.
            self._watch_pieces()
            return
        state = self.crew_state()
        decision = self.policy.decide(config, state)
        if decision.target != state.size:
            logger.info(
                "Scaling job runner processes before=%s after=%s reason=%s waiting=%s busy=%s memory_percent=%s",
                state.size,
                decision.target,
                decision.reason,
                state.waiting,
                state.busy,
                state.memory_percent,
            )
            self._resize(decision.target)
            self._tell(
                WorkerScaled(
                    node=self.node,
                    processes_before=state.size,
                    processes_after=decision.target,
                    reason=decision.reason,
                )
            )
        self._watch_pieces()
        now = self.clock()
        if self.last_beat_at is None or now - self.last_beat_at >= config.heartbeat_seconds:
            self.last_beat_at = now
            self._beat(config, memory_percent=state.memory_percent, cores=state.cores)

    def crew_state(self) -> CrewState:
        try:
            backlog = self.backlog()
            waiting = backlog.waiting if backlog is not None else 0
        except Exception:
            logger.warning("Could not read the jobs backlog; not scaling this round")
            waiting = None
        resources = self.resources
        return CrewState(
            size=self.pool.size(),
            busy=self.pool.busy(),
            waiting=waiting,
            memory_percent=resources.memory_percent() if resources else None,
            cores=resources.cpu_count() if resources else 1,
        )

    def _beat(
        self, config: SupervisorConfig, *, memory_percent: float | None = None, cores: int | None = None, stopped: bool = False
    ) -> None:
        now = self.wall_clock()
        if cores is None:
            cores = self.resources.cpu_count() if self.resources else 1
        beat = NodeBeat(
            node=self.node,
            hostname=self.hostname,
            started_at=self.started_at or now,
            at=now,
            processes=self.pool.size(),
            busy=self.pool.busy(),
            max_processes=config.resolved_max(cores),
            memory_percent=memory_percent,
            stopped=stopped,
        )
        try:
            self.heartbeat(beat, now - timedelta(seconds=config.node_retention_seconds))
        except Exception:
            logger.warning("Could not note the heartbeat in worker_nodes node=%s stopped=%s", self.node, stopped)

    def _tell(self, event: DomainEvent) -> None:
        try:
            self.announce(event)
        except Exception:
            logger.warning("Could not announce a worker event type=%s", event.event_type)

    def shutdown(self) -> None:
        grace = self.config().shutdown_grace_seconds
        logger.info("Supervisor shutting down grace_seconds=%s", grace)
        self.pool.stop(grace)
        for running in reversed(self.pieces):
            running.stop.set()
            if running.thread is not None:
                running.thread.join(PIECE_STOP_SECONDS)
                if running.thread.is_alive():
                    logger.warning("A piece did not stop in time piece=%s", running.piece.name)

    def _resize(self, target: int) -> None:
        size = self.pool.size()
        if size < target:
            self.pool.grow(target - size)
        elif size > target:
            self.pool.shrink(size - target)

    def _start(self, running: _RunningPiece) -> None:
        def body() -> None:
            set_worker_name(running.piece.name)  # a new thread starts with an empty context
            try:
                running.piece.run(running.stop)
            except BaseException:
                logger.exception("A piece crashed piece=%s", running.piece.name)

        running.thread = threading.Thread(target=body, name=running.piece.name, daemon=True)
        running.restart_at = None
        running.thread.start()

    def _watch_pieces(self) -> None:
        now = self.clock()
        for running in self.pieces:
            if running.stop.is_set() or (running.thread is not None and running.thread.is_alive()):
                continue
            if running.restart_at is None:
                logger.warning(
                    "A piece ended on its own; starting it again piece=%s in_seconds=%s",
                    running.piece.name,
                    self.restart_delay_seconds,
                )
                running.restart_at = now + self.restart_delay_seconds
            elif now >= running.restart_at:
                self._start(running)
