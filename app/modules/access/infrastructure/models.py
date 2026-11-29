from datetime import datetime

from sqlalchemy import String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.infrastructure.db.base import Base
from app.shared.infrastructure.db.types import PreciseDateTime

NO_ID = ""  # instead of NULL: MySQL lets NULLs repeat in a unique index


class AccessRuleModel(Base):
    """One rule of decision 27. Subject and scope are type + id, so new types need no new columns (B-095).

    There are no foreign keys: ``scope_id`` may be a clip, a category or a tag, and
    ``subject_id`` a user, and each of those tables belongs to another module.
    """

    __tablename__ = "access_rules"
    __table_args__ = (
        UniqueConstraint(
            "subject_type", "subject_id", "action", "scope_type", "scope_id", name="uq_access_rules_subject_action_scope"
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    subject_type: Mapped[str] = mapped_column(String(16), nullable=False)
    subject_id: Mapped[str] = mapped_column(String(36), nullable=False, default=NO_ID)
    effect: Mapped[str] = mapped_column(String(8), nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    scope_type: Mapped[str] = mapped_column(String(16), nullable=False)
    scope_id: Mapped[str] = mapped_column(String(36), nullable=False, default=NO_ID, index=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(PreciseDateTime, nullable=False)
