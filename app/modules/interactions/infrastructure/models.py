from datetime import datetime
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.infrastructure.db.base import Base
from app.shared.infrastructure.db.types import PreciseDateTime


class VideoFavoriteModel(Base):
    __tablename__ = "video_favorites"
    __table_args__ = (
        UniqueConstraint("video_id", "user_id", name="uq_video_favorites_video_user"),
    )

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid4()),
    )
    video_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("videos.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.current_timestamp(),
    )


class VideoReactionModel(Base):
    __tablename__ = "video_reactions"
    __table_args__ = (
        UniqueConstraint(
            "video_id",
            "user_id",
            "reaction_type",
            name="uq_video_reactions_video_user_type",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid4()),
    )
    video_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("videos.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    reaction_type: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.current_timestamp(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.current_timestamp(),
        server_onupdate=func.current_timestamp(),
    )


class VideoViewModel(Base):
    """Seen and not seen (B-070): one row per user and clip; deleting either deletes it."""

    __tablename__ = "video_views"
    __table_args__ = (UniqueConstraint("video_id", "user_id", name="uq_video_views_video_user"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    video_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("videos.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    seen: Mapped[bool] = mapped_column(Boolean, nullable=False)
    seen_at: Mapped[datetime | None] = mapped_column(PreciseDateTime, nullable=True)
    first_seen_at: Mapped[datetime | None] = mapped_column(PreciseDateTime, nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(PreciseDateTime, nullable=True)
    view_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_origin: Mapped[str | None] = mapped_column(String(16), nullable=True)
    last_device: Mapped[str | None] = mapped_column(String(50), nullable=True)


class VideoCommentModel(Base):
    """Comments on a clip (B-071). A deleted one stays, with who deleted it; deleting the clip deletes them."""

    __tablename__ = "video_comments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    video_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("videos.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Deleting a user deletes their comments, as with favorites and reactions.
    author_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    parent_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("video_comments.id", ondelete="CASCADE"), nullable=True
    )
    text: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(PreciseDateTime, nullable=False, index=True)
    edited_at: Mapped[datetime | None] = mapped_column(PreciseDateTime, nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(PreciseDateTime, nullable=True)
    deleted_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
