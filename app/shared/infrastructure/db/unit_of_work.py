from sqlalchemy.orm import Session

from app.shared.domain.events import Envelope
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.infrastructure.messaging.context import (
    current_actor_id,
    current_causation_id,
    current_correlation_id,
)
from app.shared.infrastructure.messaging.outbox import WROTE_OUTBOX, add_to_outbox, notify_outbox_written


class SqlAlchemyUnitOfWork(UnitOfWork):
    def __init__(self, session: Session) -> None:
        self.session = session
        self._tracked: list[object] = []

    def track(self, *entities: object) -> None:
        for entity in entities:
            if not any(entity is tracked for tracked in self._tracked):
                self._tracked.append(entity)

    def commit(self) -> None:
        """Write the tracked entities' events to the outbox, then commit everything together.

        Why it exists:
            Decision 12: an event exists only if its change was saved. If the
            commit fails, the events go back to their entities, so a retry of
            the same use case still has them.
        """
        pending = [(entity, entity.pull_events()) for entity in self._tracked if hasattr(entity, "pull_events")]
        wrote_events = any(events for _, events in pending)
        try:
            if wrote_events:
                correlation_id = current_correlation_id()
                causation_id = current_causation_id()
                actor_id = current_actor_id()
                for _, events in pending:
                    for event in events:
                        envelope = Envelope.wrap(
                            event, correlation_id=correlation_id, causation_id=causation_id, actor_id=actor_id
                        )
                        add_to_outbox(self.session, event, envelope)
            self.session.commit()
        except Exception:
            for entity, events in pending:
                for event in events:
                    entity.record_event(event)
            raise
        self._tracked.clear()
        if self.session.info.pop(WROTE_OUTBOX, False):
            notify_outbox_written()

    def rollback(self) -> None:
        self.session.rollback()
        self.session.info.pop(WROTE_OUTBOX, None)
        self._tracked.clear()


def flush_changes(session: Session) -> None:
    """Send pending changes to the database without ending the transaction.

    Why it exists: repositories used to ``commit`` and then reload the row,
    which also expired every loaded object and brought back values set by the
    database (``updated_at``, server defaults). Expiring after the flush keeps
    those fresh values while the unit of work decides when to commit.

    Raises:
        sqlalchemy.exc.IntegrityError: if the database rejects the changes.
    """
    session.flush()
    session.expire_all()
