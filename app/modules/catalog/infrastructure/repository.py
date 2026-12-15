from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.catalog.domain.catalog import (
    VideoCategory,
    VideoCategoryCreate,
    VideoTag,
    VideoTagCreate,
)
from app.modules.catalog.domain.ports import VideoCategoryRepository, VideoTagRepository
from app.modules.catalog.infrastructure.mappers import (
    video_category_model_to_domain,
    video_tag_model_to_domain,
)
from app.modules.catalog.infrastructure.models import VideoCategoryModel, VideoTagModel
from app.shared.infrastructure.db.search import matches_text
from app.shared.infrastructure.db.unit_of_work import flush_changes


class SqlAlchemyVideoCategoryRepository(VideoCategoryRepository):
    def __init__(self, session: Session) -> None:
        self.session = session

    def list(self) -> list[VideoCategory]:
        models = self.session.scalars(
            select(VideoCategoryModel).order_by(VideoCategoryModel.name.asc())
        ).all()

        return [video_category_model_to_domain(model) for model in models]

    def search(self, *, name: str | None = None) -> list[VideoCategory]:
        statement = select(VideoCategoryModel)
        if name:
            statement = statement.where(matches_text(VideoCategoryModel.name, f"%{name}%"))
        statement = statement.order_by(VideoCategoryModel.name.asc())

        models = self.session.scalars(statement).all()
        return [video_category_model_to_domain(model) for model in models]

    def get_by_id(self, category_id: UUID) -> VideoCategory | None:
        model = self.session.get(VideoCategoryModel, str(category_id))
        if model is None:
            return None

        return video_category_model_to_domain(model)

    def by_ids(self, category_ids: Iterable[UUID]) -> list[VideoCategory]:
        statement = select(VideoCategoryModel).where(VideoCategoryModel.id.in_([str(i) for i in category_ids]))
        return [video_category_model_to_domain(model) for model in self.session.scalars(statement)]

    def create(self, category: VideoCategoryCreate) -> VideoCategory:
        model = VideoCategoryModel(
            name=category.name,
            source=category.source.value,
            steam_appid=category.steam_appid,
            steamgriddb_game_id=category.steamgriddb_game_id,
            thumbnail_vertical_url=category.thumbnail_vertical_url,
            thumbnail_horizontal_url=category.thumbnail_horizontal_url,
            thumbnail_vertical_image=category.thumbnail_vertical_image,
            thumbnail_vertical_content_type=category.thumbnail_vertical_content_type,
            thumbnail_horizontal_image=category.thumbnail_horizontal_image,
            thumbnail_horizontal_content_type=category.thumbnail_horizontal_content_type,
        )
        self.session.add(model)
        flush_changes(self.session)
        self.session.refresh(model)

        return video_category_model_to_domain(model)

    def update(self, category_id: UUID, category: VideoCategoryCreate) -> VideoCategory | None:
        model = self.session.get(VideoCategoryModel, str(category_id))
        if model is None:
            return None
        model.name = category.name
        model.thumbnail_vertical_url = category.thumbnail_vertical_url
        model.thumbnail_horizontal_url = category.thumbnail_horizontal_url
        model.thumbnail_vertical_image = category.thumbnail_vertical_image
        model.thumbnail_vertical_content_type = category.thumbnail_vertical_content_type
        model.thumbnail_horizontal_image = category.thumbnail_horizontal_image
        model.thumbnail_horizontal_content_type = category.thumbnail_horizontal_content_type
        flush_changes(self.session)
        self.session.refresh(model)
        return video_category_model_to_domain(model)

    def delete(self, category_id: UUID) -> bool:
        model = self.session.get(VideoCategoryModel, str(category_id))
        if model is None:
            return False
        self.session.delete(model)
        flush_changes(self.session)
        return True

    def upsert_steam_category(self, category: VideoCategoryCreate) -> VideoCategory:
        model = None
        if category.steam_appid is not None:
            model = self.session.scalar(
                select(VideoCategoryModel).where(
                    VideoCategoryModel.steam_appid == category.steam_appid
                )
            )
        if model is None and category.steamgriddb_game_id is not None:
            model = self.session.scalar(
                select(VideoCategoryModel).where(
                    VideoCategoryModel.steamgriddb_game_id
                    == category.steamgriddb_game_id
                )
            )
        if model is None:
            model = self.session.scalar(
                select(VideoCategoryModel).where(VideoCategoryModel.name == category.name)
            )

        if model is None:
            return self.create(category)

        model.name = category.name
        model.source = category.source.value
        model.steam_appid = category.steam_appid
        model.steamgriddb_game_id = category.steamgriddb_game_id
        model.thumbnail_vertical_url = category.thumbnail_vertical_url
        model.thumbnail_horizontal_url = category.thumbnail_horizontal_url
        flush_changes(self.session)
        self.session.refresh(model)

        return video_category_model_to_domain(model)


class SqlAlchemyVideoTagRepository(VideoTagRepository):
    def __init__(self, session: Session) -> None:
        self.session = session

    def list(self) -> list[VideoTag]:
        models = self.session.scalars(
            select(VideoTagModel).order_by(VideoTagModel.name.asc())
        ).all()

        return [video_tag_model_to_domain(model) for model in models]

    def get_by_id(self, tag_id: UUID) -> VideoTag | None:
        model = self.session.get(VideoTagModel, str(tag_id))
        if model is None:
            return None

        return video_tag_model_to_domain(model)

    def by_ids(self, tag_ids: Iterable[UUID]) -> list[VideoTag]:
        statement = select(VideoTagModel).where(VideoTagModel.id.in_([str(i) for i in tag_ids]))
        return [video_tag_model_to_domain(model) for model in self.session.scalars(statement)]

    def search(
        self,
        *,
        id: str | None = None,
        name: str | None = None,
    ) -> list[VideoTag]:
        conditions = []
        if id:
            conditions.append(VideoTagModel.id.ilike(f"%{id}%"))
        if name:
            conditions.append(matches_text(VideoTagModel.name, f"%{name}%"))

        statement = select(VideoTagModel)
        if conditions:
            statement = statement.where(*conditions)
        statement = statement.order_by(VideoTagModel.name.asc())

        models = self.session.scalars(statement).all()
        return [video_tag_model_to_domain(model) for model in models]

    def create(self, tag: VideoTagCreate) -> VideoTag:
        model = self.session.scalar(
            select(VideoTagModel).where(VideoTagModel.name == tag.name)
        )
        if model is None:
            model = VideoTagModel(name=tag.name)
            self.session.add(model)
            flush_changes(self.session)
            self.session.refresh(model)

        return video_tag_model_to_domain(model)

    def update(self, tag_id: UUID, tag: VideoTagCreate) -> VideoTag | None:
        model = self.session.get(VideoTagModel, str(tag_id))
        if model is None:
            return None

        model.name = tag.name
        flush_changes(self.session)
        self.session.refresh(model)

        return video_tag_model_to_domain(model)

    def delete(self, tag_id: UUID) -> bool:
        model = self.session.get(VideoTagModel, str(tag_id))
        if model is None:
            return False

        self.session.delete(model)
        flush_changes(self.session)

        return True
