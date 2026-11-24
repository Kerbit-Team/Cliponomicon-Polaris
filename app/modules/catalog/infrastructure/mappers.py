from uuid import UUID

from app.modules.catalog.domain.catalog import VideoCategory, VideoCategorySource, VideoTag
from app.modules.catalog.infrastructure.models import VideoCategoryModel, VideoTagModel


def video_category_model_to_domain(model: VideoCategoryModel) -> VideoCategory:
    return VideoCategory(
        id=UUID(model.id),
        name=model.name,
        source=VideoCategorySource(model.source or VideoCategorySource.CUSTOM.value),
        steam_appid=model.steam_appid,
        steamgriddb_game_id=model.steamgriddb_game_id,
        thumbnail_vertical_url=model.thumbnail_vertical_url,
        thumbnail_horizontal_url=model.thumbnail_horizontal_url,
        thumbnail_vertical_image=model.thumbnail_vertical_image,
        thumbnail_vertical_content_type=model.thumbnail_vertical_content_type,
        thumbnail_horizontal_image=model.thumbnail_horizontal_image,
        thumbnail_horizontal_content_type=model.thumbnail_horizontal_content_type,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


def video_tag_model_to_domain(model: VideoTagModel) -> VideoTag:
    return VideoTag(
        id=UUID(model.id),
        name=model.name,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )
