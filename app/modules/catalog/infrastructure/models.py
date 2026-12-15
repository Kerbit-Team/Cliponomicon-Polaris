from datetime import datetime
from uuid import uuid4

from sqlalchemy import (
    DateTime,
    Integer,
    LargeBinary,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.infrastructure.db.base import Base
from app.shared.infrastructure.db.types import UniqueName


class VideoCategoryModel(Base):
    __tablename__ = "video_categories"
    __table_args__ = (UniqueConstraint("name", name="uq_video_categories_name"),)

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid4()),
    )
    name: Mapped[str] = mapped_column(UniqueName, nullable=False)
    source: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="custom",
        server_default="custom",
    )
    steam_appid: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    steamgriddb_game_id: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        index=True,
    )
    thumbnail_vertical_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    thumbnail_horizontal_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    thumbnail_vertical_image: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    thumbnail_vertical_content_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    thumbnail_horizontal_image: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    thumbnail_horizontal_content_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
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


class VideoTagModel(Base):
    __tablename__ = "video_tags"
    __table_args__ = (UniqueConstraint("name", name="uq_video_tags_name"),)

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid4()),
    )
    name: Mapped[str] = mapped_column(UniqueName, nullable=False)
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
