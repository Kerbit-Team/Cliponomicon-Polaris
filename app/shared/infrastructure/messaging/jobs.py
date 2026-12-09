"""The job runner: takes orders from JOBS, runs them and reports the result (step 1.6b, decisions 16 to 18)."""

import threading
import time
from collections.abc import Callable, Iterable

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.shared.domain.events import JOBS_SUBJECT_PREFIX, Envelope
from app.shared.domain.jobs import JobFailed, JobRoute, JobRunning, JobSucceeded, PermanentJobError
from app.shared.domain.messaging import BusMessage, EventBus
from app.shared.domain.workers import JobAborted
from app.shared.infrastructure.logging import get_logger, job_id_context, request_id_context, set_job_id
from app.shared.infrastructure.messaging.outbox import SqlAlchemyOutbox
from app.shared.infrastructure.messaging.processed_messages import (
    ProcessedMessageModel,
    SqlAlchemyProcessedMessages,
)

logger = get_logger(__name__)

CONSUMER = "jobs"
FETCH_SECONDS = 1.0
REDELIVER_AFTER_ERROR_SECONDS = 5
PAUSED_SECONDS = 1.0
MAX_ERROR_LENGTH = 2000


class JobRunner:
    """Runs one job at a time; several runners can share the work (one consumer, a work queue).

    Why it exists:
        The orchestrator decides retries (decision 18), so a handler error is
        not retried here: it is reported as ``worker.job.failed`` (temporary,
        or permanent for ``PermanentJobError`` and invalid data) and the job is
        acked. Only a crash makes JetStream deliver the job again, once it has
        gone ``ack_wait`` without a «still on it», which a long handler sends
        every ``heartbeat_seconds``. The orchestrator gets its own «still on
        it» (``worker.job.running``) every ``alive_seconds``, so a step that
        runs longer than its silence limit is not given up (B-080). The result
        and the ``processed_messages`` note are saved together, so a
        redelivered job that already reported is just acked.
    """

    def __init__(
        self,
        session_factory: Callable[[], Session],
        bus: EventBus,
        routes: Iterable[JobRoute],
        unit_of_work_factory: Callable[[Session], object],
        heartbeat_seconds: Callable[[], float],
        *,
        on_busy: Callable[[bool], None] | None = None,
        max_in_flight: Callable[[], int | None] = lambda: None,
        alive_seconds: Callable[[], float | None] = lambda: None,
        paused: Callable[[], bool] = lambda: False,
    ) -> None:
        self.paused = paused
        self.alive_seconds = alive_seconds
        self.max_in_flight = max_in_flight
        self.on_busy = on_busy or (lambda _working: None)
        self.session_factory = session_factory
        self.bus = bus
        self.routes = {route.order.job_type: route for route in routes}
        self.unit_of_work_factory = unit_of_work_factory
        self.heartbeat_seconds = heartbeat_seconds

    def run(self, stop: threading.Event) -> None:
        logger.info("Job runner started job_types=%s", ",".join(sorted(self.routes)) or "-")
        while not stop.is_set():
            if self.paused():  # maintenance (B-080): no new job until it ends
                stop.wait(PAUSED_SECONDS)
                continue
            try:
                self.round()
            except Exception:
                logger.exception("A job runner round failed; trying again")
                stop.wait(REDELIVER_AFTER_ERROR_SECONDS)
        logger.info("Job runner stopped")

    def round(self) -> bool:
        """Take one job (waiting up to a second) and run it; False if none came."""
        heartbeat = self.heartbeat_seconds()
        messages = self.bus.fetch(
            CONSUMER,
            f"{JOBS_SUBJECT_PREFIX}>",
            max_messages=1,
            timeout_seconds=FETCH_SECONDS,
            ack_wait_seconds=heartbeat * 3,
            max_ack_pending=self.max_in_flight(),
        )
        for message in messages:
            self._run(message, heartbeat)
        return bool(messages)

    def _run(self, message: BusMessage, heartbeat: float) -> None:
        envelope = message.envelope
        request_token = request_id_context.set(envelope.correlationid)
        job_token = set_job_id(envelope.id)
        try:
            if self._already_reported(envelope.id):
                logger.info("Job already reported; acking it again type=%s", envelope.type)
                message.ack()
                return
            self.on_busy(True)
            try:
                outcome = self._execute(envelope, message, heartbeat)
            except JobAborted:
                # The supervisor is ending this process: the job goes back to the queue for another one.
                logger.warning("Job cut short by a shutdown; handing it back type=%s", envelope.type)
                message.retry(0)
                raise
            finally:
                self.on_busy(False)
            try:
                self._report(envelope, outcome)
            except Exception:
                logger.exception("Could not save a job result; the job will run again type=%s", envelope.type)
                message.retry(REDELIVER_AFTER_ERROR_SECONDS)
                return
            message.ack()
        finally:
            request_id_context.reset(request_token)
            job_id_context.reset(job_token)

    def _already_reported(self, job_id: str) -> bool:
        with self.session_factory() as session:
            return (
                session.scalar(
                    select(ProcessedMessageModel.message_id).where(
                        ProcessedMessageModel.consumer == CONSUMER, ProcessedMessageModel.message_id == job_id
                    )
                )
                is not None
            )

    def _execute(self, envelope: Envelope, message: BusMessage, heartbeat: float) -> JobSucceeded | JobFailed:
        def failed(error: str, *, permanent: bool) -> JobFailed:
            return JobFailed(job_id=envelope.id, job_type=envelope.type, error=error[:MAX_ERROR_LENGTH], permanent=permanent)

        route = self.routes.get(envelope.type)
        if route is None:
            logger.error("No handler for a job type=%s", envelope.type)
            return failed(f"No handler for {envelope.type}", permanent=True)
        try:
            order = route.order.model_validate(envelope.data)
        except ValidationError as error:
            logger.error("Refused a job with invalid data type=%s", envelope.type)
            return failed(f"Invalid order: {error.error_count()} errors", permanent=True)

        done = threading.Event()
        alive_every = self.alive_seconds()
        clock = time.monotonic
        told_orchestrator = clock()

        def still_on_it() -> None:
            nonlocal told_orchestrator
            while not done.wait(min(heartbeat, alive_every) if alive_every else heartbeat):
                try:
                    message.in_progress()
                except Exception:
                    logger.warning("Could not tell the bus the job is still running type=%s", envelope.type)
                if alive_every and clock() - told_orchestrator >= alive_every:
                    told_orchestrator = clock()
                    self._tell_alive(envelope)

        beat = threading.Thread(target=still_on_it, name="job-heartbeat", daemon=True)
        beat.start()
        try:
            route.handler(order)
        except PermanentJobError as error:
            logger.warning("Job failed for good type=%s error=%s", envelope.type, error)
            return failed(str(error) or type(error).__name__, permanent=True)
        except Exception as error:
            logger.exception("Job failed type=%s", envelope.type)
            return failed(f"{type(error).__name__}: {error}", permanent=False)
        finally:
            done.set()
            beat.join(timeout=5)
        logger.info("Job done type=%s", envelope.type)
        return JobSucceeded(job_id=envelope.id, job_type=envelope.type)

    def _tell_alive(self, envelope: Envelope) -> None:
        try:
            with self.session_factory() as session:
                unit_of_work = self.unit_of_work_factory(session)
                SqlAlchemyOutbox(session).add(
                    JobRunning(job_id=envelope.id, job_type=envelope.type),
                    correlation_id=envelope.correlationid,
                    causation_id=envelope.id,
                )
                unit_of_work.commit()
        except Exception:
            logger.warning("Could not tell the orchestrator the job is still running type=%s", envelope.type)

    def _report(self, envelope: Envelope, outcome: JobSucceeded | JobFailed) -> None:
        with self.session_factory() as session:
            unit_of_work = self.unit_of_work_factory(session)
            SqlAlchemyProcessedMessages(session).first_time(CONSUMER, envelope.id)
            SqlAlchemyOutbox(session).add(outcome, correlation_id=envelope.correlationid, causation_id=envelope.id)
            unit_of_work.commit()
