from datetime import datetime

from sqlalchemy import DateTime, String, func
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.shared.domain.messaging import ProcessedMessages
from app.shared.infrastructure.db.base import Base


class ProcessedMessageModel(Base):
    """Messages a consumer already handled (decision 13)."""

    __tablename__ = "processed_messages"

    consumer: Mapped[str] = mapped_column(String(120), primary_key=True)
    message_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    processed_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp(), index=True
    )


class SqlAlchemyProcessedMessages(ProcessedMessages):
    """Notes the message in the caller's session; the consumer's commit saves it with its effect."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def first_time(self, consumer: str, message_id: str) -> bool:
        """See ``ProcessedMessages.first_time``.

        Why it exists:
            If two processes handle the same message at once, the primary key
            rejects the second note (``IntegrityError`` on flush or commit).
            Its transaction fails and the broker redelivers the message, which
            is then seen as already handled.
        """
        if self.session.get(ProcessedMessageModel, (consumer, message_id)) is not None:
            return False
        self.session.add(ProcessedMessageModel(consumer=consumer, message_id=message_id))
        self.session.flush()
        return True
