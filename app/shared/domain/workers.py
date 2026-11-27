"""The worker role's crew: processes that run jobs, kept by the supervisor (step 1.7a, decision 20)."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from app.shared.domain.events import DomainEvent


class JobAborted(BaseException):  # noqa: N818 (it is a signal, not an error)
    """Raised inside a child when the supervisor ends it before its job is done.

    A BaseException, so ``except Exception`` in a handler does not swallow it:
    the job runner hands the job back to the queue and the child exits.
    """


@dataclass(frozen=True)
class SupervisorConfig:
    """What the owner tunes in the backoffice («Supervisor»); read before every round."""

    min_processes: int = 1
    max_processes: int = 0  # 0: automatic, cores − 1 (at least 1)
    idle_seconds: float = 120  # without work before one process goes
    memory_limit_percent: int = 85  # no new process above it
    cooldown_seconds: float = 15  # between two changes of size
    shutdown_grace_seconds: float = 300  # jobs in progress may finish within it
    nice: int = 10  # priority of the children
    heartbeat_seconds: float = 10  # between two notes in ``worker_nodes``
    node_retention_seconds: float = 24 * 3600  # stopped or down nodes are forgotten after it

    def resolved_max(self, cores: int) -> int:
        top = self.max_processes or max(cores - 1, 1)
        return max(top, self.min_processes)


class WorkerPool(ABC):
    """Child processes that each run jobs, one at a time.

    ``size`` counts the children that are working or waiting for work; a child
    asked to stop (``shrink``) no longer counts, even while it finishes its job.
    """

    @abstractmethod
    def size(self) -> int: ...

    @abstractmethod
    def busy(self) -> int:
        """Children running a job right now."""

    @abstractmethod
    def grow(self, count: int = 1) -> None: ...

    @abstractmethod
    def shrink(self, count: int = 1) -> None:
        """Ask ``count`` children to stop after their current job."""

    @abstractmethod
    def reap(self) -> int:
        """Forget the children that ended; returns how many ended without being asked (they died)."""

    @abstractmethod
    def stop(self, grace_seconds: float) -> None:
        """Ordered shutdown: no new jobs, wait up to ``grace_seconds``, then end the rest (their jobs go back)."""


# --- scaling (step 1.7b) ----------------------------------------------------------------


class SystemResources(ABC):
    """What the container may use: its limits when it has them (cgroup), the machine's otherwise."""

    @abstractmethod
    def cpu_count(self) -> int: ...

    @abstractmethod
    def memory_percent(self) -> float | None:
        """Memory in use, as a percentage of what the container may use; None if it cannot be read."""


@dataclass(frozen=True)
class CrewState:
    """What the supervisor sees each round."""

    size: int
    busy: int  # children of this container running a job now
    waiting: int | None  # jobs nobody took yet (whole instance); None: NATS did not answer
    memory_percent: float | None
    cores: int


@dataclass(frozen=True)
class ScaleDecision:
    target: int
    reason: str  # "" when nothing changes


class ScalingPolicy:
    """Decision 20: one more child while jobs wait; one less after a while without work.

    Why it exists:
        The rules in one place, without processes or NATS, so they are tested
        with a fake clock. Rules, in order:
        1. never under the minimum or over the maximum (at once, no waiting);
        2. at most one change every ``cooldown_seconds`` (hysteresis);
        3. one more if jobs wait, there is room and memory is under its limit
           (unknown memory does not stop it);
        4. one less after ``idle_seconds`` with nothing waiting and some child
           of this container idle.
        Without an answer from NATS it only keeps the minimum and maximum.
    """

    def __init__(self, clock) -> None:
        self.clock = clock
        self.last_change_at: float | None = None
        self.idle_since: float | None = None

    def decide(self, config: SupervisorConfig, state: CrewState) -> ScaleDecision:
        now = self.clock()
        top = config.resolved_max(state.cores)
        if state.size < config.min_processes:
            return self._change(config.min_processes, "minimum", now)
        if state.size > top:
            return self._change(top, "maximum", now)
        idle = state.waiting == 0 and state.busy < state.size
        if not idle:
            self.idle_since = None
        elif self.idle_since is None:
            self.idle_since = now
        if self.last_change_at is not None and now - self.last_change_at < config.cooldown_seconds:
            return ScaleDecision(state.size, "")
        memory_ok = state.memory_percent is None or state.memory_percent < config.memory_limit_percent
        if state.waiting and state.size < top and memory_ok:
            return self._change(state.size + 1, "backlog", now)
        if idle and state.size > config.min_processes and now - self.idle_since >= config.idle_seconds:
            self.idle_since = now  # the next one waits a whole idle period again
            return self._change(state.size - 1, "idle", now)
        return ScaleDecision(state.size, "")

    def _change(self, target: int, reason: str, now: float) -> ScaleDecision:
        self.last_change_at = now
        return ScaleDecision(target, reason)


# --- what the supervisor tells the rest (decision 15) -------------------------------------


class WorkerStarted(DomainEvent):
    event_type = "worker.started"
    module = "worker"

    node: str
    processes: int


class WorkerStopped(DomainEvent):
    event_type = "worker.stopped"
    module = "worker"

    node: str


class WorkerScaled(DomainEvent):
    event_type = "worker.scaled"
    module = "worker"

    node: str
    processes_before: int
    processes_after: int
    reason: str  # minimum, maximum, backlog or idle


# --- visibility: one row per supervisor in ``worker_nodes`` (B-088) -------------------------


class NodeState(StrEnum):
    RUNNING = "running"
    STOPPED = "stopped"  # ordered shutdown
    DOWN = "down"  # no heartbeat for a while: killed, frozen or cut off from the database


@dataclass(frozen=True)
class NodeBeat:
    """What a supervisor notes about itself on each heartbeat, and once more when it stops."""

    node: str
    hostname: str
    started_at: datetime
    at: datetime
    processes: int
    busy: int
    max_processes: int
    memory_percent: float | None
    stopped: bool = False


@dataclass(frozen=True)
class WorkerNode:
    node: str
    hostname: str
    started_at: datetime
    last_seen_at: datetime
    stopped: bool
    processes: int
    busy: int
    max_processes: int
    memory_percent: float | None

    def state(self, now: datetime, down_after_seconds: float) -> NodeState:
        """Down is worked out when reading: a dead container cannot write that it died."""
        if self.stopped:
            return NodeState.STOPPED
        if now - self.last_seen_at > timedelta(seconds=down_after_seconds):
            return NodeState.DOWN
        return NodeState.RUNNING


class WorkerNodes(ABC):
    """The ``worker_nodes`` table; like every repository, it does not commit."""

    @abstractmethod
    def save(self, beat: NodeBeat) -> None:
        """Create or update the row of ``beat.node``."""

    @abstractmethod
    def forget_before(self, moment: datetime) -> int:
        """Delete the nodes last seen before ``moment``; returns how many."""

    @abstractmethod
    def list(self) -> list[WorkerNode]:
        """Every node, the most recently started first."""
