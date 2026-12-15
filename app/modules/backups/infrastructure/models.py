"""Tables of backups (B-080): the destinations and the record of copies."""

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, String
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.infrastructure.db.base import Base
from app.shared.infrastructure.db.types import PreciseDateTime, UniqueName


class BackupDestinationModel(Base):
    __tablename__ = "backup_destinations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(UniqueName, nullable=False, unique=True)
    folder: Mapped[str] = mapped_column(String(500), nullable=False)
    for_database: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    for_videos: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    checked_at: Mapped[datetime | None] = mapped_column(PreciseDateTime, nullable=True)
    check_error: Mapped[str | None] = mapped_column(String(255), nullable=True)


class BackupCopyModel(Base):
    """One copy (decision 38a). No foreign key to the destination: a copy outlives a deleted destination."""

    __tablename__ = "backup_copies"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    destination_id: Mapped[str] = mapped_column(String(36), nullable=False)
    destination_name: Mapped[str] = mapped_column(String(100), nullable=False)
    path: Mapped[str] = mapped_column(String(1000), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    started_at: Mapped[datetime] = mapped_column(PreciseDateTime, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(PreciseDateTime, nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    checksum: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    paired_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    chain_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
