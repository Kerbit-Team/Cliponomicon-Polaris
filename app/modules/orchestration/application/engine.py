"""The orchestrator's decisions: start flows, send each step's order, react to results (step 1.6a)."""

from collections.abc import Callable, Iterable
from datetime import datetime, timedelta
from uuid import uuid4

from app.modules.orchestration.application.errors import FlowNotFoundError, FlowStateError
from app.modules.orchestration.domain.flows import FlowDefinition, StepAttempt
from app.modules.orchestration.domain.model import Flow, FlowStatus, FlowStep, RetryPolicy, StepStatus
from app.modules.orchestration.domain.ports import FlowRepository
from app.shared.domain.events import Envelope
from app.shared.domain.jobs import JobFailed, JobRunning, JobSucceeded
from app.shared.domain.messaging import Outbox
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)

NO_ANSWER_ERROR = "No answer from the job runner in time"
MAX_ERROR_LENGTH = 2000


class Orchestrator:
    """Moves flows forward. The caller owns the transaction: it commits after each call.

    Why it exists:
        Decisions 16, 18 and 19. Sending an order and marking its step as sent
        happen in the same transaction (the order goes through the outbox), so
        a crash never leaves a step sent without an order, or the other way
        round. A result is matched by the order's id; a result for an older
        order of the same step (a retry overtook it) is ignored.
    """

    def __init__(
        self,
        flows: Iterable[FlowDefinition],
        repository: FlowRepository,
        outbox: Outbox,
        policy: Callable[[], RetryPolicy],
        now: Callable[[], datetime],
    ) -> None:
        self.definitions = {flow.name: flow for flow in flows}
        self.triggers: dict[str, list[FlowDefinition]] = {}
        for flow in self.definitions.values():
            for trigger in flow.triggers:
                self.triggers.setdefault(trigger.event_type, []).append(flow)
        self.repository = repository
        self.outbox = outbox
        self.policy = policy
        self.now = now

    # --- messages from the bus -------------------------------------------------

    def handle(self, envelope: Envelope) -> list[Flow]:
        """React to one event; returns the flows it started (if any)."""
        if envelope.type == JobSucceeded.event_type:
            self._succeeded(JobSucceeded.model_validate(envelope.data), envelope.id)
            return []
        if envelope.type == JobFailed.event_type:
            self._failed(JobFailed.model_validate(envelope.data), envelope.id)
            return []
        if envelope.type == JobRunning.event_type:
            self._alive(JobRunning.model_validate(envelope.data))
            return []
        started = []
        for definition in self.triggers.get(envelope.type, []):
            context = definition.context(envelope.data)
            if context is None:
                continue
            if definition.one_running_per_context and self.repository.has_running(definition.name, context):
                logger.info(
                    "Event ignored: its flow is already running flow=%s event=%s id=%s",
                    definition.name, envelope.type, envelope.id,
                )
                continue
            started.append(
                self.start(definition.name, context, correlation_id=envelope.correlationid, cause_id=envelope.id)
            )
        return started

    def start(self, flow_type: str, context: dict, *, correlation_id: str, cause_id: str | None = None) -> Flow:
        """Create a flow and send its first order at once."""
        definition = self.definitions[flow_type]
        now = self.now()
        flow = Flow(
            id=str(uuid4()),
            flow_type=flow_type,
            status=FlowStatus.RUNNING,
            correlation_id=correlation_id,
            trigger_message_id=cause_id,
            context=context,
            created_at=now,
            updated_at=now,
            steps=[FlowStep(id=str(uuid4()), position=index, name=step.name) for index, step in enumerate(definition.steps)],
        )
        self.repository.add(flow)
        self._dispatch(flow, flow.steps[0], cause_id)
        self.repository.save(flow)
        logger.info("Flow started flow_id=%s flow=%s", flow.id, flow_type)
        return flow

    def _succeeded(self, result: JobSucceeded, result_id: str) -> None:
        flow, step = self._step_for(result.job_id)
        if step is None:
            return
        now = self.now()
        step.status, step.finished_at, step.last_error = StepStatus.SUCCEEDED, now, None
        following = flow.current_step()
        if following is None:
            flow.status, flow.finished_at = FlowStatus.COMPLETED, now
            logger.info("Flow completed flow_id=%s flow=%s", flow.id, flow.flow_type)
        else:
            self._dispatch(flow, following, result_id)
        flow.updated_at = now
        self.repository.save(flow)

    def _alive(self, notice: JobRunning) -> None:
        """A long job is still on it: its step's silence limit counts again from now (B-080)."""
        flow, step = self._step_for(notice.job_id)
        if step is None:
            return
        step.alive_at = self.now()
        self.repository.save(flow)

    def _failed(self, result: JobFailed, result_id: str | None) -> None:
        flow, step = self._step_for(result.job_id)
        if step is None:
            return
        self._fail(flow, step, result.error, permanent=result.permanent)
        self.repository.save(flow)

    def _step_for(self, job_id: str) -> tuple[Flow | None, FlowStep | None]:
        flow = self.repository.find_by_job(job_id)
        step = flow.step_for_job(job_id) if flow is not None else None
        if flow is None or step is None or flow.status != FlowStatus.RUNNING or step.status != StepStatus.DISPATCHED:
            logger.info("Ignored a job message that no step is waiting for job_id=%s", job_id)
            return None, None
        return flow, step

    # --- the clock -------------------------------------------------------------

    def tick(self) -> int:
        """Send the retries that are due and give up waiting on silent steps; returns how many steps moved."""
        now = self.now()
        policy = self.policy()
        silent_since = now - timedelta(minutes=policy.step_timeout_minutes)
        moved = 0
        for flow in self.repository.due(now, silent_since):
            step = flow.current_step()
            if step is None:
                continue
            if step.status == StepStatus.WAITING and step.next_attempt_at is not None and step.next_attempt_at <= now:
                self._dispatch(flow, step, step.job_id)
            elif step.status == StepStatus.DISPATCHED and step.last_heard() is not None and step.last_heard() <= silent_since:
                logger.warning("A step got no answer in time flow_id=%s step=%s", flow.id, step.name)
                self._fail(flow, step, NO_ANSWER_ERROR, permanent=False)
            else:
                continue
            self.repository.save(flow)
            moved += 1
        return moved

    # --- what people do from the backoffice (step 1.6d) -----------------------------

    def cancel(self, flow_id: str) -> Flow:
        """Stop a running flow: nothing else is sent, and a late result is ignored.

        A job already running is not interrupted; its handler must be safe to
        finish on its own.

        Raises:
            FlowNotFoundError, FlowStateError: missing, or not running.
        """
        flow = self._locked(flow_id, FlowStatus.RUNNING, "cancel")
        now = self.now()
        for step in flow.steps:
            if step.status in (StepStatus.PENDING, StepStatus.DISPATCHED, StepStatus.WAITING):
                step.status, step.finished_at, step.next_attempt_at = StepStatus.CANCELLED, now, None
        flow.status, flow.finished_at, flow.updated_at = FlowStatus.CANCELLED, now, now
        self.repository.save(flow)
        logger.info("Flow cancelled flow_id=%s flow=%s", flow.id, flow.flow_type)
        return flow

    def retry(self, flow_id: str) -> Flow:
        """Bring a dead flow back: its dead step starts again with all its attempts and a new order.

        Raises:
            FlowNotFoundError, FlowStateError: missing, or not dead.
        """
        flow = self._locked(flow_id, FlowStatus.DEAD, "retry")
        step = next(step for step in flow.steps if step.status == StepStatus.DEAD)
        step.attempts, step.finished_at = 0, None
        flow.status, flow.finished_at = FlowStatus.RUNNING, None
        self._dispatch(flow, step, None)
        self.repository.save(flow)
        logger.info("Dead flow retried flow_id=%s flow=%s step=%s", flow.id, flow.flow_type, step.name)
        return flow

    def discard(self, flow_id: str) -> Flow:
        """Give up on a dead flow for good; the purge forgets it like any finished flow.

        Raises:
            FlowNotFoundError, FlowStateError: missing, or not dead.
        """
        flow = self._locked(flow_id, FlowStatus.DEAD, "discard")
        now = self.now()
        for step in flow.steps:
            if step.status in (StepStatus.PENDING, StepStatus.DEAD):
                step.status, step.finished_at = StepStatus.DISCARDED, step.finished_at or now
        flow.status, flow.finished_at, flow.updated_at = FlowStatus.DISCARDED, now, now
        self.repository.save(flow)
        logger.info("Dead flow discarded flow_id=%s flow=%s", flow.id, flow.flow_type)
        return flow

    def _locked(self, flow_id: str, expected: FlowStatus, action: str) -> Flow:
        flow = self.repository.get(flow_id, lock=True)
        if flow is None:
            raise FlowNotFoundError(flow_id)
        if flow.status != expected:
            raise FlowStateError(f"Cannot {action} a flow that is {flow.status.value}")
        return flow

    # --- shared moves ----------------------------------------------------------

    def _dispatch(self, flow: Flow, step: FlowStep, cause_id: str | None) -> None:
        definition = self.definitions[flow.flow_type]
        number = step.attempts + 1
        attempt = StepAttempt(number=number, last=number - 1 >= self.policy().max_retries)
        order = definition.steps[step.position].order(flow.context, attempt)
        now = self.now()
        step.job_id = self.outbox.add(
            order, message_id=str(uuid4()), correlation_id=flow.correlation_id, causation_id=cause_id
        )
        step.status, step.attempts = StepStatus.DISPATCHED, step.attempts + 1
        step.dispatched_at, step.alive_at, step.next_attempt_at = now, None, None
        flow.updated_at = now

    def _fail(self, flow: Flow, step: FlowStep, error: str, *, permanent: bool) -> None:
        policy = self.policy()
        now = self.now()
        step.last_error = error[:MAX_ERROR_LENGTH]
        retries_done = step.attempts - 1
        if permanent or retries_done >= policy.max_retries:
            step.status, step.finished_at = StepStatus.DEAD, now
            flow.status = FlowStatus.DEAD
            logger.warning(
                "Flow is dead flow_id=%s flow=%s step=%s attempts=%s permanent=%s",
                flow.id,
                flow.flow_type,
                step.name,
                step.attempts,
                permanent,
            )
        else:
            step.status = StepStatus.WAITING
            step.next_attempt_at = now + timedelta(minutes=policy.delay_minutes(retries_done + 1))
        flow.updated_at = now
