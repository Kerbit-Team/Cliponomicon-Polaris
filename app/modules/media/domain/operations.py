"""Worker events: the history of the old RQ worker, kept until B-134 removes it (1.3c-3; RQ left in 1.8b)."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID


@dataclass(frozen=True)
class WorkerEvent:
    id: str
    event_type: str
    level: str
    message: str
    video_id: UUID | None
    job_id: str | None
    worker_name: str
    metadata: dict[str, Any] | None
    created_at: datetime


@dataclass(frozen=True)
class NewWorkerEvent:
    event_type: str
    message: str
    level: str = "info"
    video_id: UUID | str | None = None
    job_id: str | None = None
    worker_name: str = "jaimito_worker"
    metadata: dict[str, Any] | None = field(default=None)


@dataclass(frozen=True)
class WorkerEventFilters:
    video_id: UUID | None = None
    job_id: str | None = None
    level: str | None = None
    event_type: str | None = None
    worker_name: str | None = None
    search: str | None = None  # in the event type or the message
    created_from: datetime | None = None
    created_to: datetime | None = None


@dataclass(frozen=True)
class WorkerEventPage:
    items: list[WorkerEvent]
    total: int


class WorkerEventLog(ABC):
    @abstractmethod
    def record(self, event: NewWorkerEvent) -> None:
        """Add the event to the caller's session; whoever orchestrates commits it."""

    @abstractmethod
    def list(self, filters: WorkerEventFilters, *, limit: int, offset: int) -> WorkerEventPage:
        """Newest first."""

    @abstractmethod
    def get(self, event_id: str) -> WorkerEvent | None: ...
