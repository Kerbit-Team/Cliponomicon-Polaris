from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.infrastructure.db.base import Base


class ClipperProfileModel(Base):
    """A clipper's profile (B-073): counted from videos and the ACL, never edited by hand except the star clip."""

    __tablename__ = "clipper_profiles"
    __table_args__ = (Index("ix_clipper_profiles_listing", "clip_count", "username"),)

    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    # Copies of the names, only to order and search; the response reads them live from accounts.
    username: Mapped[str] = mapped_column(String(100), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    clip_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    # No foreign keys to videos or catalog (decision 2): a recount clears what no longer exists.
    star_category_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    star_clip_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    last_clip_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
