from datetime import datetime
from typing import TYPE_CHECKING
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    Float,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.shared.infrastructure.db.base import Base
from app.modules.accounts.infrastructure.models import UserModel
from app.modules.catalog.infrastructure.models import VideoCategoryModel, VideoTagModel

if TYPE_CHECKING:
    # Defined in media (B-086, step 0.5); SQLAlchemy resolves them by name at runtime.
    from app.modules.media.infrastructure.models import VideoProcessingErrorModel, VideoVariantModel


class VideoModel(Base):
    __tablename__ = "videos"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid4()),
    )
    owner_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    edited: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="0")
    edited_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    processing_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        server_default="pending",
    )
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    aspect_ratio: Mapped[str | None] = mapped_column(String(8), nullable=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    source_created_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    thumbnail_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # A thumbnail change (B-074): its state, the last request (the only one whose result is kept) and a version
    # that goes up with each change, for the thumbnail URL. Written by media, like the processing columns.
    thumbnail_status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="ready")
    thumbnail_error: Mapped[str | None] = mapped_column(String(255), nullable=True)
    thumbnail_request_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    thumbnail_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    favorite_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default="0",
    )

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

    category_assignments: Mapped[list["VideoCategoryAssignmentModel"]] = relationship(
        back_populates="video",
        cascade="all, delete-orphan",
    )
    tag_assignments: Mapped[list["VideoTagAssignmentModel"]] = relationship(
        back_populates="video",
        cascade="all, delete-orphan",
    )
    variants: Mapped[list["VideoVariantModel"]] = relationship(
        back_populates="video",
        cascade="all, delete-orphan",
    )
    processing_errors: Mapped[list["VideoProcessingErrorModel"]] = relationship(
        back_populates="video",
        cascade="all, delete-orphan",
        order_by="VideoProcessingErrorModel.attempt",
    )
    owner: Mapped[UserModel] = relationship()


class VideoCategoryAssignmentModel(Base):
    __tablename__ = "video_category_assignments"
    __table_args__ = (
        UniqueConstraint(
            "video_id",
            "category_id",
            name="uq_video_category_assignments_video_category",
        ),
    )

    video_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("videos.id", ondelete="CASCADE"),
        primary_key=True,
    )
    category_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("video_categories.id", ondelete="CASCADE"),
        primary_key=True,
    )

    video: Mapped[VideoModel] = relationship(back_populates="category_assignments")
    category: Mapped[VideoCategoryModel] = relationship()


class VideoTagAssignmentModel(Base):
    __tablename__ = "video_tag_assignments"
    __table_args__ = (
        UniqueConstraint(
            "video_id",
            "tag_id",
            name="uq_video_tag_assignments_video_tag",
        ),
    )

    video_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("videos.id", ondelete="CASCADE"),
        primary_key=True,
    )
    tag_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("video_tags.id", ondelete="CASCADE"),
        primary_key=True,
    )

    video: Mapped[VideoModel] = relationship(back_populates="tag_assignments")
    tag: Mapped[VideoTagModel] = relationship()


