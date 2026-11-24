from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.modules.catalog.domain.catalog import VideoCategory, VideoTag


class VideoCategoryResponse(BaseModel):
    id: UUID
    name: str
    source: str
    steam_appid: int | None
    steamgriddb_game_id: int | None
    thumbnail_vertical_url: str | None
    thumbnail_horizontal_url: str | None

    @classmethod
    def from_domain(cls, category: VideoCategory) -> "VideoCategoryResponse":
        return cls(
            id=category.id,
            name=category.name,
            source=category.source.value,
            steam_appid=category.steam_appid,
            steamgriddb_game_id=category.steamgriddb_game_id,
            thumbnail_vertical_url=category.thumbnail_vertical_url,
            thumbnail_horizontal_url=category.thumbnail_horizontal_url,
        )


class VideoTagResponse(BaseModel):
    id: UUID
    name: str

    @classmethod
    def from_domain(cls, tag: VideoTag) -> "VideoTagResponse":
        return cls(id=tag.id, name=tag.name)


class VideoTagCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)

    @field_validator("name", mode="before")
    @classmethod
    def name_must_not_be_blank(cls, value: str) -> str:
        name = value.strip()
        if not name:
            raise ValueError("name cannot be blank")
        return name


class VideoCategoryCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    thumbnail_vertical_url: str | None = Field(default=None, max_length=1000)
    thumbnail_horizontal_url: str | None = Field(default=None, max_length=1000)

    @field_validator("name", mode="before")
    @classmethod
    def name_must_not_be_blank(cls, value: str) -> str:
        name = value.strip()
        if not name:
            raise ValueError("name cannot be blank")
        return name


class SteamGridDbGameResponse(BaseModel):
    id: int
    name: str
    types: list[str] = Field(default_factory=list)
    verified: bool | None = None


class SteamGridDbGridResponse(BaseModel):
    id: int | None
    url: str
    thumb: str | None
    width: int | None
    height: int | None
    style: str | None
    nsfw: bool | None
    humor: bool | None
    epilepsy: bool | None


class SteamGridDbGridListResponse(BaseModel):
    items: list[SteamGridDbGridResponse]
    limit: int
    offset: int
    has_more: bool
    next_offset: int | None


class SteamVideoCategoryImportRequest(BaseModel):
    steam_appid: int | None = Field(default=None, gt=0)
    steamgriddb_game_id: int | None = Field(default=None, gt=0)
    thumbnail_vertical_url: str | None = Field(default=None, max_length=1000)
    thumbnail_horizontal_url: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def at_least_one_external_id(self):
        if self.steam_appid is None and self.steamgriddb_game_id is None:
            raise ValueError("steam_appid or steamgriddb_game_id is required")
        return self
