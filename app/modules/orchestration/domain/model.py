"""Flows and their steps: the state the orchestrator keeps in MySQL (decisions 16, 18 and 19)."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum


class FlowStatus(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    DEAD = "dead"  # a step ran out of attempts or failed for good; waits for «Reintentar» or «Descartar»
    CANCELLED = "cancelled"
    DISCARDED = "discarded"


class StepStatus(StrEnum):
    PENDING = "pending"  # not reached yet
    DISPATCHED = "dispatched"  # its order is out; waiting for the result
    WAITING = "waiting"  # failed for now; tries again at next_attempt_at
    SUCCEEDED = "succeeded"
    DEAD = "dead"
    CANCELLED = "cancelled"
    DISCARDED = "discarded"


FINISHED_FLOW_STATUSES = frozenset({FlowStatus.COMPLETED, FlowStatus.CANCELLED, FlowStatus.DISCARDED})


@dataclass
class FlowStep:
    id: str
    position: int
    name: str
    status: StepStatus = StepStatus.PENDING
    attempts: int = 0
    job_id: str | None = None  # id of the last order sent; a result for any other id is stale
    next_attempt_at: datetime | None = None
    dispatched_at: datetime | None = None
    alive_at: datetime | None = None  # last «still on it» of the order sent (B-080)
    finished_at: datetime | None = None
    last_error: str | None = None

    def last_heard(self) -> datetime | None:
        """When the step last showed signs of life: its last «still on it», else when its order was sent."""
        return self.alive_at or self.dispatched_at


@dataclass
class Flow:
    id: str
    flow_type: str
    status: FlowStatus
    correlation_id: str
    trigger_message_id: str | None
    context: dict
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None = None
    steps: list[FlowStep] = field(default_factory=list)

    def current_step(self) -> FlowStep | None:
        """The first step not done yet; None when all succeeded."""
        return next((step for step in self.steps if step.status != StepStatus.SUCCEEDED), None)

    def step_for_job(self, job_id: str) -> FlowStep | None:
        return next((step for step in self.steps if step.job_id == job_id), None)


@dataclass(frozen=True)
class RetryPolicy:
    """From the «Orquestación» settings (decision 18)."""

    max_retries: int = 3
    retry_delays_minutes: tuple[int, ...] = (1, 5, 15)
    step_timeout_minutes: int = 60

    def delay_minutes(self, retry_number: int) -> int:
        """Wait before retry ``retry_number`` (1 = first); past the list, the last value repeats."""
        delays = self.retry_delays_minutes or (1,)
        return delays[min(retry_number, len(delays)) - 1]
