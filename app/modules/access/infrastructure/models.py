from datetime import datetime

from sqlalchemy import Integer, String, UniqueConstraint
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


class TemporaryLinkModel(Base):
    """A temporary link (decision 28, B-069). Only the hash of its code is kept.

    No foreign keys, like ``access_rules``: the clip and the creator belong to
    other modules. The clip deletion flow deletes the links of its clip.
    """

    __tablename__ = "temporary_links"
    __table_args__ = (UniqueConstraint("code_hash", name="uq_temporary_links_code_hash"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    clip_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    code_prefix: Mapped[str] = mapped_column(String(8), nullable=False)
    audience: Mapped[str] = mapped_column(String(16), nullable=False)
    actions: Mapped[str] = mapped_column(String(64), nullable=False)  # comma separated, sorted
    expires_at: Mapped[datetime] = mapped_column(PreciseDateTime, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(PreciseDateTime, nullable=True)
    created_by: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(PreciseDateTime, nullable=False)
    uses: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_used_at: Mapped[datetime | None] = mapped_column(PreciseDateTime, nullable=True)
