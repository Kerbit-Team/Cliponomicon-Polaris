"""What the job runner says about each job it ran (step 1.6, decisions 15 and 18).

The orchestrator matches ``job_id`` (the id of the order's envelope) with the
step that sent it, and decides what comes next.
"""

from collections.abc import Callable
from dataclasses import dataclass

from app.shared.domain.events import DomainEvent, JobOrder


class JobSucceeded(DomainEvent):
    event_type = "worker.job.succeeded"
    module = "worker"

    job_id: str
    job_type: str


class JobFailed(DomainEvent):
    """``permanent``: retrying will not help (e.g. a corrupt file); each module classifies its errors."""

    event_type = "worker.job.failed"
    module = "worker"

    job_id: str
    job_type: str
    error: str
    permanent: bool = False


class JobRunning(DomainEvent):
    """«Still on it» (B-080): a long job tells the orchestrator now and then, so its step is not given up as silent."""

    event_type = "worker.job.running"
    module = "worker"

    job_id: str
    job_type: str


class PermanentJobError(Exception):
    """Raised by a job handler when retrying cannot help (decision 18); any other error counts as temporary."""


@dataclass(frozen=True)
class JobRoute:
    """Who runs an order: each module lists its routes in its ``public.py``; bootstrap gathers them.

    The handler must be idempotent: if the runner dies after the handler but
    before saving the result, the job runs again.
    """

    order: type[JobOrder]
    handler: Callable[[JobOrder], None]
