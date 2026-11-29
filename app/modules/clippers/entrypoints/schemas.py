from datetime import datetime
from uuid import UUID

from pydantic import BaseModel

from app.modules.clippers.application.profiles import ClipperView, ClipperViewPage


class StarCategoryResponse(BaseModel):
    id: UUID
    name: str


class StarClipResponse(BaseModel):
    id: UUID
    title: str
    thumbnail_url: str | None


class ClipperResponse(BaseModel):
    user_id: UUID
    username: str
    display_name: str | None
    avatar_url: str | None
    clip_count: int
    star_category: StarCategoryResponse | None
    star_clip: StarClipResponse | None
    last_clip_at: datetime | None

    @classmethod
    def from_view(cls, view: ClipperView) -> "ClipperResponse":
        return cls(
            user_id=view.user_id,
            username=view.username,
            display_name=view.display_name,
            avatar_url=f"/clippers/{view.user_id}/avatar" if view.has_avatar else None,
            clip_count=view.clip_count,
            star_category=(
                StarCategoryResponse(id=view.star_category.id, name=view.star_category.name)
                if view.star_category
                else None
            ),
            star_clip=(
                StarClipResponse(id=view.star_clip.id, title=view.star_clip.title, thumbnail_url=view.star_clip.thumbnail_url)
                if view.star_clip
                else None
            ),
            last_clip_at=view.last_clip_at,
        )


class ClipperListResponse(BaseModel):
    items: list[ClipperResponse]
    total: int
    limit: int
    offset: int

    @classmethod
    def from_page(cls, page: ClipperViewPage, limit: int, offset: int) -> "ClipperListResponse":
        return cls(items=[ClipperResponse.from_view(view) for view in page.items], total=page.total, limit=limit, offset=offset)


class StarClipRequest(BaseModel):
    video_id: UUID
