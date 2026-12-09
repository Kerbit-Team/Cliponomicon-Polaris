"""The relay: publishes the outbox to the bus, in order, from a single active instance (step 1.5c, decision 11b)."""

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.shared.domain.events import Envelope
from app.shared.domain.locks import DistributedLock, LockHandle
from app.shared.domain.messaging import EventBus, StreamLimits
from app.shared.infrastructure.db.types import utc_now
from app.shared.infrastructure.logging import get_logger, request_id_context
from app.shared.infrastructure.messaging.outbox import OUTBOX_SIGNAL, OutboxMessageModel
from app.shared.infrastructure.messaging.processed_messages import ProcessedMessageModel

logger = get_logger(__name__)

RELAY_LOCK = "outbox-relay"
BATCH_SIZE = 100
PURGE_EVERY_SECONDS = 3600
MAX_ERROR_LENGTH = 1000


@dataclass(frozen=True)
class RelayConfig:
    """What the owner tunes in the backoffice; whoever starts the relay reads it before every round."""

    poll_seconds: float = 5
    outbox_retention_days: int = 7  # 0: published rows are never deleted
    processed_retention_days: int = 14  # 0: never deleted
    limits: StreamLimits = field(default_factory=StreamLimits)


class OutboxRelay:
    """Moves outbox rows to the bus.

    Why it exists:
        Decision 11b. Rows go out in creation order (``sequence``), so only one
        relay may work at a time: the one holding the ``outbox-relay`` lock;
        the rest wait as standby and take over if it dies. When a row cannot be
        published the round stops there, to keep the order, and is retried on
        the next round. A row is marked as published right after the bus
        confirms it; if the relay dies in between, the row goes again and the
        bus drops the repeat by its id.
    """

    def __init__(
        self,
        session_factory: Callable[[], Session],
        bus: EventBus,
        lock: DistributedLock,
        config: Callable[[], RelayConfig],
        *,
        batch_size: int = BATCH_SIZE,
        purge_every_seconds: float = PURGE_EVERY_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = utc_now,
        paused: Callable[[], bool] = lambda: False,
    ) -> None:
        self.paused = paused
        self.session_factory = session_factory
        self.bus = bus
        self.lock = lock
        self.config = config
        self.batch_size = batch_size
        self.purge_every_seconds = purge_every_seconds
        self.clock = clock
        self.now = now

    # --- one round ------------------------------------------------------------

    def publish_pending(self) -> int:
        """Publish every pending row in order; stop at the first failure. Returns how many went out."""
        published = 0
        while True:
            with self.session_factory() as session:
                rows = session.scalars(
                    select(OutboxMessageModel)
                    .where(OutboxMessageModel.published_at.is_(None))
                    .order_by(OutboxMessageModel.sequence)
                    .limit(self.batch_size)
                ).all()
                for row in rows:
                    if not self._publish_row(session, row):
                        return published
                    published += 1
            if len(rows) < self.batch_size:
                return published

    def _publish_row(self, session: Session, row: OutboxMessageModel) -> bool:
        correlation = row.envelope.get("correlationid") or "-"
        token = request_id_context.set(correlation)  # every log line of this message carries its chain
        try:
            row.attempts += 1
            try:
                self.bus.publish(row.subject, Envelope.model_validate(row.envelope))
            except Exception as error:
                row.last_error = f"{type(error).__name__}: {error}"[:MAX_ERROR_LENGTH]
                session.commit()
                logger.warning(
                    "Could not publish an outbox message; the relay stops here to keep the order "
                    "sequence=%s type=%s attempts=%s error=%s",
                    row.sequence,
                    row.message_type,
                    row.attempts,
                    row.last_error,
                )
                return False
            row.published_at = self.now()
            row.last_error = None
            session.commit()
            logger.info("Published outbox message sequence=%s type=%s", row.sequence, row.message_type)
            return True
        finally:
            request_id_context.reset(token)

    def purge(self, config: RelayConfig) -> tuple[int, int]:
        """Delete published rows and processed-message notes older than their retention (decision 11c and 13)."""
        now = self.now()
        removed_outbox = removed_processed = 0
        with self.session_factory() as session:
            if config.outbox_retention_days > 0:
                removed_outbox = session.execute(
                    delete(OutboxMessageModel).where(
                        OutboxMessageModel.published_at.is_not(None),
                        OutboxMessageModel.published_at < now - timedelta(days=config.outbox_retention_days),
                    )
                ).rowcount
            if config.processed_retention_days > 0:
                removed_processed = session.execute(
                    delete(ProcessedMessageModel).where(
                        ProcessedMessageModel.processed_at < now - timedelta(days=config.processed_retention_days)
                    )
                ).rowcount
            session.commit()
        if removed_outbox or removed_processed:
            logger.info("Purged messages outbox=%s processed_messages=%s", removed_outbox, removed_processed)
        return removed_outbox, removed_processed

    # --- the loop -------------------------------------------------------------

    def run(self, stop: threading.Event) -> None:
        """Wait as standby until this process holds the lock, then lead until it is lost or ``stop`` is set."""
        while not stop.is_set():
            try:
                handle = self.lock.acquire(RELAY_LOCK)
            except Exception:
                logger.exception("Could not ask for the relay lock")
                handle = None
            if handle is None:
                stop.wait(self.config().poll_seconds)
                continue
            logger.info("This relay is now the active one")
            try:
                self._lead(handle, stop)
            finally:
                handle.release()
        logger.info("Relay stopped")

    def _lead(self, handle: LockHandle, stop: threading.Event) -> None:
        applied_limits: StreamLimits | None = None
        next_purge_at = self.clock()
        while not stop.is_set():
            if not handle.is_held():
                logger.warning("The relay lost its lock; back to standby")
                return
            config = self.config()
            if self.paused():
                # Maintenance (B-080): a restore is replacing the outbox table.
                stop.wait(min(config.poll_seconds, 1.0))
                continue
            try:
                if config.limits != applied_limits:
                    self.bus.ensure_streams(config.limits)
                    applied_limits = config.limits
                self.publish_pending()
                if self.clock() >= next_purge_at:
                    self.purge(config)
                    next_purge_at = self.clock() + self.purge_every_seconds
            except Exception:
                logger.exception("A relay round failed; trying again in the next one")
            try:
                # A commit with events wakes us at once; otherwise we look again after poll_seconds.
                self.bus.wait_for_signal(OUTBOX_SIGNAL, config.poll_seconds)
            except Exception:
                stop.wait(config.poll_seconds)
