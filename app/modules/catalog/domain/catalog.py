from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from uuid import UUID


class VideoCategorySource(str, Enum):
    CUSTOM = "custom"
    STEAM = "steam"


@dataclass
class VideoCategory:
    id: UUID
    name: str
    source: VideoCategorySource
    steam_appid: int | None
    steamgriddb_game_id: int | None
    thumbnail_vertical_url: str | None
    thumbnail_horizontal_url: str | None
    thumbnail_vertical_image: bytes | None
    thumbnail_vertical_content_type: str | None
    thumbnail_horizontal_image: bytes | None
    thumbnail_horizontal_content_type: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class VideoCategoryCreate:
    name: str
    source: VideoCategorySource = VideoCategorySource.CUSTOM
    steam_appid: int | None = None
    steamgriddb_game_id: int | None = None
    thumbnail_vertical_url: str | None = None
    thumbnail_horizontal_url: str | None = None
    thumbnail_vertical_image: bytes | None = None
    thumbnail_vertical_content_type: str | None = None
    thumbnail_horizontal_image: bytes | None = None
    thumbnail_horizontal_content_type: str | None = None


@dataclass
class VideoTag:
    id: UUID
    name: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class VideoTagCreate:
    name: str
