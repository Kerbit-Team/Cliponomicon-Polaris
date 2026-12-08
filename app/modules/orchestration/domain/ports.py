from abc import ABC, abstractmethod
from datetime import datetime

from app.modules.orchestration.domain.model import Flow, FlowStatus
from app.modules.orchestration.domain.schedules import Schedule


class FlowRepository(ABC):
    """Flows and their steps. Like every repository, it never commits."""

    @abstractmethod
    def add(self, flow: Flow) -> None: ...

    @abstractmethod
    def save(self, flow: Flow) -> None:
        """Write back the flow and every step."""

    @abstractmethod
    def get(self, flow_id: str, *, lock: bool = False) -> Flow | None:
        """``lock``: hold the row until the commit, so the orchestrator and a person never overwrite each other."""

    @abstractmethod
    def find(
        self, *, status: FlowStatus | None = None, flow_type: str | None = None, limit: int = 50, offset: int = 0
    ) -> tuple[list[Flow], int]:
        """One page of flows, newest first, and how many match."""

    @abstractmethod
    def count_by_status(self) -> dict[FlowStatus, int]: ...

    @abstractmethod
    def has_running(self, flow_type: str, context: dict) -> bool:
        """Whether a running flow of ``flow_type`` has exactly this context."""

    @abstractmethod
    def find_by_job(self, job_id: str) -> Flow | None:
        """The flow whose step sent the order ``job_id``, locked until the commit."""

    @abstractmethod
    def due(self, now: datetime, dispatched_before: datetime) -> list[Flow]:
        """Running flows with a step to retry by ``now``, or one last heard of before ``dispatched_before`` (locked).

        «Last heard of» is the step's last «still on it», or when its order was sent if none came.
        """

    @abstractmethod
    def purge(self, *, finished_before: datetime | None, dead_before: datetime | None) -> tuple[int, int]:
        """Delete flows finished (completed, cancelled, discarded) or dead before each date; None keeps them.

        Returns how many finished and dead flows went.
        """


class ScheduleRepository(ABC):
    """The stored state of the scheduled tasks. It never commits."""

    @abstractmethod
    def get(self, name: str) -> Schedule | None: ...

    @abstractmethod
    def add(self, schedule: Schedule) -> None: ...

    @abstractmethod
    def save(self, schedule: Schedule) -> None: ...

    @abstractmethod
    def all(self) -> list[Schedule]: ...
