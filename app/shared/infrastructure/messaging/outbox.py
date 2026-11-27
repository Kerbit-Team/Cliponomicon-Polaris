from collections.abc import Callable
from datetime import datetime

from sqlalchemy import JSON, BigInteger, DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.shared.domain.events import Envelope, Message
from app.shared.domain.messaging import Outbox
from app.shared.infrastructure.db.base import Base
from app.shared.infrastructure.logging import get_logger
from app.shared.infrastructure.messaging.context import current_actor_id, current_causation_id, current_correlation_id

logger = get_logger(__name__)

# The relay waits for this signal; a commit that wrote events sends it.
OUTBOX_SIGNAL = "outbox"

_outbox_notifier: Callable[[], None] | None = None


def set_outbox_notifier(notifier: Callable[[], None] | None) -> None:
    """What to call after a commit that wrote events (the API sends the relay a signal); None: nothing."""
    global _outbox_notifier
    _outbox_notifier = notifier


def notify_outbox_written() -> None:
    """Tell the relay there is something new. Never fails: the relay also looks every few seconds."""
    if _outbox_notifier is None:
        return
    try:
        _outbox_notifier()
    except Exception:
        logger.warning("Could not signal the relay; it will find the new messages on its next look")


class OutboxMessageModel(Base):
    """A message waiting to be published, written in the same transaction as the change (decision 11a)."""

    __tablename__ = "outbox"

    # Publication order: an increasing number, because MySQL dates have no fractions of a second.
    sequence: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    message_id: Mapped[str] = mapped_column(String(36), nullable=False, unique=True)
    module: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    message_type: Mapped[str] = mapped_column(String(120), nullable=False)
    subject: Mapped[str] = mapped_column(String(200), nullable=False)
    envelope: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


# Set on a session when it queued messages, so its commit signals the relay.
WROTE_OUTBOX = "cliponomicon.wrote_outbox"


def add_to_outbox(session: Session, message: Message, envelope: Envelope) -> None:
    session.add(
        OutboxMessageModel(
            message_id=envelope.id,
            module=message.module,
            message_type=envelope.type,
            subject=message.subject(),
            envelope=envelope.model_dump(mode="json"),
        )
    )
    session.info[WROTE_OUTBOX] = True


class SqlAlchemyOutbox(Outbox):
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(
        self,
        message: Message,
        *,
        message_id: str | None = None,
        correlation_id: str | None = None,
        causation_id: str | None = None,
    ) -> str:
        envelope = Envelope.wrap(
            message,
            correlation_id=correlation_id or current_correlation_id(),
            causation_id=causation_id or current_causation_id(),
            actor_id=current_actor_id(),
            message_id=message_id,
        )
        add_to_outbox(self.session, message, envelope)
        return envelope.id


def count_unpublished(session) -> int:
    """Outbox rows the relay has not published yet (for «Estado»)."""
    from sqlalchemy import func, select

    return session.scalar(
        select(func.count()).select_from(OutboxMessageModel).where(OutboxMessageModel.published_at.is_(None))
    ) or 0
