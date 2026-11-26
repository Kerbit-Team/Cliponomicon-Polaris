"""Operating the processing pipeline: queue jobs and worker events (step 1.3c-3)."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

QUEUE_JOB_STATUSES = ("queued", "started", "failed")


@dataclass(frozen=True)
class QueueJob:
    id: str
    video_id: str  # "-" when the job does not say which clip it is
    status: str  # one of QUEUE_JOB_STATUSES
    attempts: int
    enqueued_at: datetime | None


@dataclass(frozen=True)
class QueueSummary:
    reachable: bool  # whether Redis answered
    detail: str  # "Healthy" or the error type when it did not
    queued: int = 0
    started: int = 0
    failed: int = 0
    workers: int = 0  # workers connected to the queue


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


class ProcessingQueueAdmin(ABC):
    """Look at and act on the jobs of the processing queue (RQ)."""

    @abstractmethod
    def summary(self) -> QueueSummary:
        """Counts of the queue; ``reachable`` False (and zeros) if Redis does not answer."""

    @abstractmethod
    def jobs(self) -> list[QueueJob]:
        """Queued, started and failed jobs; empty if the queue cannot be reached."""

    @abstractmethod
    def requeue_job(self, job_id: str) -> QueueJob | None:
        """None when the job does not exist or does not say which clip it is."""

    @abstractmethod
    def delete_job(self, job_id: str) -> bool:
        """False when the job does not exist."""

    @abstractmethod
    def clear_failed_jobs(self) -> int:
        """How many failed jobs were deleted."""


class WorkerEventLog(ABC):
    @abstractmethod
    def record(self, event: NewWorkerEvent) -> None:
        """Add the event to the caller's session; whoever orchestrates commits it."""

    @abstractmethod
    def list(self, filters: WorkerEventFilters, *, limit: int, offset: int) -> WorkerEventPage:
        """Newest first."""

    @abstractmethod
    def get(self, event_id: str) -> WorkerEvent | None: ...
