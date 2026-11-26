from collections.abc import Callable
from datetime import datetime

from sqlalchemy import JSON, BigInteger, DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.shared.domain.events import DomainEvent, Envelope
from app.shared.infrastructure.db.base import Base
from app.shared.infrastructure.logging import get_logger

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


def add_to_outbox(session: Session, event: DomainEvent, envelope: Envelope) -> None:
    session.add(
        OutboxMessageModel(
            message_id=envelope.id,
            module=event.module,
            message_type=envelope.type,
            subject=event.subject(),
            envelope=envelope.model_dump(mode="json"),
        )
    )
