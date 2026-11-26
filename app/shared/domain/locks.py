"""Distributed lock port: only one process at a time holds a name (step 1.4, decision 11b)."""

from abc import ABC, abstractmethod
from types import TracebackType


class LockHandle(ABC):
    """A lock that is held. Release it when done, or use it as a context manager."""

    name: str

    @abstractmethod
    def is_held(self) -> bool:
        """Whether this handle still holds the lock (False once released or if the connection was lost)."""

    @abstractmethod
    def release(self) -> None:
        """Let others take the lock. Calling it twice does nothing."""

    def __enter__(self) -> "LockHandle":
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.release()


class DistributedLock(ABC):
    """Chooses the single active instance of a role piece (relay, orchestrator, supervisor).

    Why it exists:
        Several worker processes may run at once, but some pieces must run in
        only one. The lock lives in the database, which every process shares,
        and is freed by the database itself if the holder dies, so another
        process can take over. Each engine has its own adapter (B-096).
    """

    @abstractmethod
    def acquire(self, name: str, *, wait_seconds: float = 0) -> LockHandle | None:
        """Take the lock, waiting up to ``wait_seconds``; None if someone else holds it."""
