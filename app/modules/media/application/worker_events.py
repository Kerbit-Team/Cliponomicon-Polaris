"""Read the worker events (step 1.3c-3). The queue operations left with RQ in the 1.8b."""

from app.modules.media.domain.operations import (
    WorkerEvent,
    WorkerEventFilters,
    WorkerEventLog,
    WorkerEventPage,
)


class WorkerEventNotFoundError(Exception):
    def __init__(self) -> None:
        super().__init__("Worker event not found")


class ListWorkerEvents:
    def __init__(self, worker_event_log: WorkerEventLog) -> None:
        self.worker_event_log = worker_event_log

    def execute(self, filters: WorkerEventFilters, *, limit: int = 100, offset: int = 0) -> WorkerEventPage:
        return self.worker_event_log.list(filters, limit=limit, offset=offset)


class GetWorkerEvent:
    def __init__(self, worker_event_log: WorkerEventLog) -> None:
        self.worker_event_log = worker_event_log

    def execute(self, event_id: str) -> WorkerEvent:
        """Raises ``WorkerEventNotFoundError``."""
        event = self.worker_event_log.get(event_id)
        if event is None:
            raise WorkerEventNotFoundError()
        return event
