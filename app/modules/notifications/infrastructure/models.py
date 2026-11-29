from datetime import datetime
from uuid import uuid4

from sqlalchemy import String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.infrastructure.db.base import Base
from app.shared.infrastructure.db.types import PreciseDateTime


class NotificationDeliveryModel(Base):
    """One notice per kind and subject (B-046): a clip id, or the carousel's day."""

    __tablename__ = "notification_deliveries"
    __table_args__ = (UniqueConstraint("kind", "subject", name="uq_notification_deliveries_kind_subject"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    # No foreign key to videos (decision 2): a deleted clip keeps its delivery, so it is never announced again.
    subject: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(PreciseDateTime, nullable=False)
