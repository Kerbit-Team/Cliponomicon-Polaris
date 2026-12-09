"""The orchestrator process: one active instance, reading every event (step 1.6a)."""

import threading
from collections.abc import Callable

from sqlalchemy.orm import Session

from app.modules.orchestration.application.engine import Orchestrator
from app.modules.orchestration.application.scheduler import Scheduler
from app.shared.domain.events import EVENTS_SUBJECT_PREFIX
from app.shared.domain.locks import DistributedLock, LockHandle
from app.shared.domain.messaging import EventBus
from app.shared.infrastructure.logging import get_logger, request_id_context
from app.shared.infrastructure.messaging.processed_messages import SqlAlchemyProcessedMessages

logger = get_logger(__name__)

ORCHESTRATOR_LOCK = "orchestrator"
CONSUMER = "orchestrator"
BATCH = 50
FETCH_SECONDS = 1.0
REDELIVER_AFTER_ERROR_SECONDS = 5
PAUSED_SECONDS = 1.0


class OrchestratorService:
    """Feeds the engine: events from the bus, then the clock, each in its own transaction.

    Why it exists:
        Only the instance holding the ``orchestrator`` lock works; the rest
        wait and take over if it dies. Each event is noted in
        ``processed_messages`` in the same transaction as its effect, so a
        redelivered event changes nothing; it is acked only after the commit.
    """

    def __init__(
        self,
        session_factory: Callable[[], Session],
        bus: EventBus,
        lock: DistributedLock,
        engine_factory: Callable[[Session], Orchestrator],
        unit_of_work_factory: Callable[[Session], object],
        *,
        scheduler_factory: Callable[[Session, Orchestrator], Scheduler] | None = None,
        standby_seconds: float = 5,
        paused: Callable[[], bool] = lambda: False,
    ) -> None:
        self.paused = paused
        self.scheduler_factory = scheduler_factory
        self.session_factory = session_factory
        self.bus = bus
        self.lock = lock
        self.engine_factory = engine_factory
        self.unit_of_work_factory = unit_of_work_factory
        self.standby_seconds = standby_seconds

    def run(self, stop: threading.Event) -> None:
        while not stop.is_set():
            try:
                handle = self.lock.acquire(ORCHESTRATOR_LOCK)
            except Exception:
                logger.exception("Could not ask for the orchestrator lock")
                handle = None
            if handle is None:
                stop.wait(self.standby_seconds)
                continue
            logger.info("This orchestrator is now the active one")
            try:
                self._lead(handle, stop)
            finally:
                handle.release()
        logger.info("Orchestrator stopped")

    def _lead(self, handle: LockHandle, stop: threading.Event) -> None:
        synced = False
        while not stop.is_set():
            if not handle.is_held():
                logger.warning("The orchestrator lost its lock; back to standby")
                return
            if self.paused():
                # Maintenance (B-080): no event, retry or silent step moves; the lock is kept.
                stop.wait(PAUSED_SECONDS)
                continue
            try:
                if not synced:
                    self.sync_schedules()
                    synced = True
                self.round()
            except Exception:
                logger.exception("An orchestrator round failed; trying again")
                stop.wait(self.standby_seconds)

    def sync_schedules(self) -> None:
        """On taking over: store new scheduled tasks and run or skip the times missed while no one led."""
        if self.scheduler_factory is None:
            return
        with self.session_factory() as session:
            unit_of_work = self.unit_of_work_factory(session)
            self.scheduler_factory(session, self.engine_factory(session)).sync()
            unit_of_work.commit()

    def round(self) -> None:
        """Handle what arrived (waiting up to a second), then the due retries, silent steps and scheduled tasks."""
        for message in self.bus.fetch(CONSUMER, f"{EVENTS_SUBJECT_PREFIX}>", max_messages=BATCH, timeout_seconds=FETCH_SECONDS):
            self._handle(message)
        with self.session_factory() as session:
            unit_of_work = self.unit_of_work_factory(session)
            engine = self.engine_factory(session)
            moved = engine.tick()
            if self.scheduler_factory is not None:
                moved += self.scheduler_factory(session, engine).tick()
            if moved:
                unit_of_work.commit()

    def _handle(self, message) -> None:
        envelope = message.envelope
        token = request_id_context.set(envelope.correlationid)  # every log line carries the chain
        try:
            with self.session_factory() as session:
                unit_of_work = self.unit_of_work_factory(session)
                try:
                    if SqlAlchemyProcessedMessages(session).first_time(CONSUMER, envelope.id):
                        self.engine_factory(session).handle(envelope)
                    unit_of_work.commit()
                except Exception:
                    unit_of_work.rollback()
                    logger.exception("Could not handle an event type=%s id=%s", envelope.type, envelope.id)
                    message.retry(REDELIVER_AFTER_ERROR_SECONDS)
                    return
            message.ack()
        finally:
            request_id_context.reset(token)
