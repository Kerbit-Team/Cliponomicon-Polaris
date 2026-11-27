"""``WorkerPool`` with real processes (``multiprocessing``, ``spawn`` start)."""

import multiprocessing
import os
import signal
import time
from collections.abc import Callable
from dataclasses import dataclass

from app.shared.domain.workers import JobAborted, WorkerPool
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)

KILL_AFTER_SECONDS = 10  # after SIGTERM, a child that does not end is killed


def _child_main(target: Callable, stop, number: int, busy, nice: int) -> None:
    """Runs in the child. ``target(stop, number, busy)`` works until ``stop`` is set.

    ``busy`` is a shared flag the child sets while it runs a job.

    Ctrl+C reaches the whole process group: the supervisor handles it, so the
    child ignores it. SIGTERM comes only from the supervisor when the grace
    time is over: it raises ``JobAborted`` in the child's main thread.
    """
    signal.signal(signal.SIGINT, signal.SIG_IGN)

    def _abort(*_):
        signal.signal(signal.SIGTERM, signal.SIG_DFL)  # a second SIGTERM ends it at once
        stop.set()
        raise JobAborted()

    signal.signal(signal.SIGTERM, _abort)
    if nice:
        os.nice(nice)
    try:
        target(stop, number, busy)
    except JobAborted:
        pass


@dataclass
class _Child:
    number: int
    process: multiprocessing.process.BaseProcess
    stop: object
    busy: object
    stopping: bool = False


class ProcessWorkerPool(WorkerPool):
    """Each child runs ``target(stop, number, busy)``, a top-level function (``spawn`` imports it anew).

    Why it exists:
        Decision 20: one process per job slot, so a heavy or broken job cannot
        stall the others, and the supervisor can add or remove slots. ``spawn``
        gives each child a clean interpreter (no copied NATS loop, threads or
        database connections from the parent).
    """

    def __init__(self, target: Callable, *, nice: Callable[[], int] = lambda: 10) -> None:
        self.target = target
        self.nice = nice
        self._context = multiprocessing.get_context("spawn")
        self._children: list[_Child] = []
        self._next_number = 1

    def size(self) -> int:
        return sum(1 for child in self._children if not child.stopping)

    def busy(self) -> int:
        return sum(1 for child in self._children if not child.stopping and child.busy.value)

    def pids(self) -> list[int]:
        return [child.process.pid for child in self._children if child.process.pid is not None]

    def grow(self, count: int = 1) -> None:
        for _ in range(count):
            stop = self._context.Event()
            busy = self._context.Value("b", 0, lock=False)
            number = self._next_number
            self._next_number += 1
            process = self._context.Process(
                target=_child_main,
                args=(self.target, stop, number, busy, self.nice()),
                name=f"job-runner-{number}",
                daemon=False,
            )
            process.start()
            self._children.append(_Child(number, process, stop, busy))
            logger.info("Started a job runner process number=%s pid=%s", number, process.pid)

    def shrink(self, count: int = 1) -> None:
        # The newest go first: the oldest keep their warm connections.
        active = [child for child in self._children if not child.stopping]
        for child in active[max(len(active) - count, 0) :]:
            child.stopping = True
            child.stop.set()
            logger.info("Asked a job runner process to stop number=%s pid=%s", child.number, child.process.pid)

    def reap(self) -> int:
        died = 0
        for child in list(self._children):
            if child.process.is_alive():
                continue
            child.process.join(0)
            self._children.remove(child)
            if child.stopping:
                logger.info("A job runner process stopped number=%s", child.number)
            else:
                died += 1
                logger.warning(
                    "A job runner process died number=%s pid=%s exitcode=%s",
                    child.number,
                    child.process.pid,
                    child.process.exitcode,
                )
        return died

    def stop(self, grace_seconds: float) -> None:
        for child in self._children:
            child.stopping = True
            child.stop.set()
        deadline = time.monotonic() + grace_seconds
        for child in self._children:
            child.process.join(max(deadline - time.monotonic(), 0))
        late = [child for child in self._children if child.process.is_alive()]
        for child in late:
            logger.warning("A job is still running after the grace time; handing it back number=%s", child.number)
            child.process.terminate()  # SIGTERM: JobAborted in the child
        kill_at = time.monotonic() + KILL_AFTER_SECONDS
        for child in late:
            child.process.join(max(kill_at - time.monotonic(), 0))
            if child.process.is_alive():
                logger.error("A job runner process did not end; killing it number=%s", child.number)
                child.process.kill()
                child.process.join(5)
        self._children.clear()
