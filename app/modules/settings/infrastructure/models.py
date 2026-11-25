from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import JSON, Boolean, DateTime, Index, String, func
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.infrastructure.db.base import Base


# Microseconds, so the history keeps its order when several changes happen in the same second.
PRECISE_DATETIME = DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class SettingValueModel(Base):
    """Only the values an owner changed; the defaults live in code (decision 32a)."""

    __tablename__ = "setting_values"

    section: Mapped[str] = mapped_column(String(100), primary_key=True)
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    # {"v": <value>} so that a stored null is not confused with "no value". Ciphertext when encrypted.
    value: Mapped[dict] = mapped_column(JSON, nullable=False)
    encrypted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_by_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )


class SettingChangeModel(Base):
    __tablename__ = "setting_changes"
    __table_args__ = (Index("ix_setting_changes_section_changed_at", "section", "changed_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    section: Mapped[str] = mapped_column(String(100), nullable=False)
    key: Mapped[str] = mapped_column(String(100), nullable=False)
    # {"v": <value>}, or NULL when it was the code default.
    old_value: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    new_value: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    encrypted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    changed_by_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    changed_by_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    restored_from_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    changed_at: Mapped[datetime] = mapped_column(PRECISE_DATETIME, nullable=False, default=_utc_now)
