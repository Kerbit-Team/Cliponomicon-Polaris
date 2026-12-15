from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, time, timedelta
from uuid import UUID

from sqlalchemy import case, func, select, update
from sqlalchemy.orm import Session, selectinload

from app.modules.videos.domain.ports import (
    VIDEO_LIST_DEFAULT_SORT_BY,
    VideoListFilters,
    VideoListResult,
    ReadyClip,
    VideoRepository,
)
from app.modules.videos.domain.video import Video, VideoCreate
from app.modules.videos.infrastructure.access_filter import access_condition
from app.modules.videos.infrastructure.mappers import video_create_to_model, video_model_to_domain
from app.modules.videos.infrastructure.models import (
    VideoCategoryAssignmentModel,
    VideoModel,
    VideoTagAssignmentModel,
)
from app.shared.infrastructure.db.unit_of_work import flush_changes

VIDEO_LIST_SORT_COLUMNS = {
    "created_at": VideoModel.created_at,
    "source_created_at": VideoModel.source_created_at,
    "updated_at": VideoModel.updated_at,
    "title": VideoModel.title,
    "favorite_count": VideoModel.favorite_count,
    "duration_seconds": VideoModel.duration_seconds,
}


class SqlAlchemyVideoRepository(VideoRepository):
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_by_id(self, video_id: UUID) -> Video | None:
        model = self._get_model(video_id)

        if model is None:
            return None

        return video_model_to_domain(model)

    def list_visible(
        self,
        *,
        filters: VideoListFilters,
        limit: int,
        offset: int,
    ) -> VideoListResult:
        conditions = self._list_conditions(filters)
        statement = (
            select(VideoModel)
            .where(*conditions)
            .options(
                selectinload(VideoModel.category_assignments).selectinload(
                    VideoCategoryAssignmentModel.category,
                ),
                selectinload(VideoModel.tag_assignments).selectinload(
                    VideoTagAssignmentModel.tag,
                ),
                selectinload(VideoModel.variants),
                selectinload(VideoModel.processing_errors),
                selectinload(VideoModel.owner),
            )
            .order_by(*self._list_order_by(filters))
            .limit(limit)
            .offset(offset)
        )
        count_statement = select(func.count(VideoModel.id)).where(*conditions)
        total = self.session.scalar(count_statement) or 0

        return VideoListResult(
            items=[video_model_to_domain(model) for model in self.session.scalars(statement)],
            total=total,
        )

    def create(self, video: VideoCreate) -> Video:
        model = video_create_to_model(video)
        self.session.add(model)
        self.session.flush()

        self._replace_category_assignments(model, video.category_ids)
        self._replace_tag_assignments(model, video.tag_ids)

        video_id = UUID(model.id)
        flush_changes(self.session)
        model = self._get_model(video_id)

        return video_model_to_domain(model)

    def update_metadata(
        self,
        video_id: UUID,
        *,
        title: str | None = None,
        description: str | None = None,
        edited: bool | None = None,
        category_ids: list[UUID] | None = None,
        tag_ids: list[UUID] | None = None,
        source_created_at: datetime | None = None,
        source_created_at_set: bool = False,
    ) -> Video | None:
        model = self._get_model(video_id)

        if model is None:
            return None

        if title is not None:
            model.title = title
        if description is not None:
            model.description = description
        if edited is not None:
            model.edited = edited
        if category_ids is not None:
            self._replace_category_assignments(model, category_ids)
        if tag_ids is not None:
            self._replace_tag_assignments(model, tag_ids)
        if source_created_at_set:
            model.source_created_at = source_created_at

        flush_changes(self.session)
        model = self._get_model(video_id)

        return video_model_to_domain(model)

    def delete(self, video_id: UUID) -> bool:
        model = self._get_model(video_id)

        if model is None:
            return False

        self.session.delete(model)
        flush_changes(self.session)

        return True

    def reassign_owner(self, from_owner_id: UUID, to_owner_id: UUID) -> int:
        result = self.session.execute(
            update(VideoModel).where(VideoModel.owner_id == str(from_owner_id)).values(owner_id=str(to_owner_id))
        )
        flush_changes(self.session)
        return result.rowcount or 0

    def _get_model(self, video_id: UUID) -> VideoModel | None:
        return get_video_model(self.session, video_id)

    def _list_conditions(self, filters: VideoListFilters) -> list:
        conditions = []
        if filters.access is not None:
            conditions.append(access_condition(filters.access))
        if filters.only_ids is not None:
            conditions.append(VideoModel.id.in_([str(video_id) for video_id in filters.only_ids]))
        if filters.except_ids:
            conditions.append(VideoModel.id.not_in([str(video_id) for video_id in filters.except_ids]))
        if filters.title:
            conditions.append(VideoModel.title.ilike(f"%{filters.title}%"))
        if filters.owner_id is not None:
            conditions.append(VideoModel.owner_id == str(filters.owner_id))
        if filters.created_from is not None:
            conditions.append(
                VideoModel.created_at
                >= datetime.combine(filters.created_from, time.min)
            )
        if filters.created_to is not None:
            conditions.append(
                VideoModel.created_at
                < datetime.combine(filters.created_to + timedelta(days=1), time.min)
            )
        if filters.edited is not None:
            conditions.append(VideoModel.edited.is_(filters.edited))
        if filters.processing_status is not None:
            conditions.append(VideoModel.processing_status == filters.processing_status)
        if filters.category_ids:
            conditions.append(
                VideoModel.category_assignments.any(
                    VideoCategoryAssignmentModel.category_id.in_(
                        [str(category_id) for category_id in filters.category_ids]
                    )
                )
            )
        if filters.tag_ids:
            conditions.append(
                VideoModel.tag_assignments.any(
                    VideoTagAssignmentModel.tag_id.in_(
                        [str(tag_id) for tag_id in filters.tag_ids]
                    )
                )
            )

        return conditions

    def _list_order_by(self, filters: VideoListFilters) -> list:
        sort_column = VIDEO_LIST_SORT_COLUMNS.get(
            filters.sort_by,
            VIDEO_LIST_SORT_COLUMNS[VIDEO_LIST_DEFAULT_SORT_BY],
        )
        sort_expression = (
            sort_column.asc()
            if filters.sort_direction == "asc"
            else sort_column.desc()
        )

        return [
            sort_column.is_(None).asc(),
            sort_expression,
            VideoModel.id.asc(),
        ]

    def _replace_category_assignments(
        self,
        model: VideoModel,
        category_ids: list[UUID],
    ) -> None:
        model.category_assignments.clear()
        self.session.flush()
        model.category_assignments.extend(
            [
                VideoCategoryAssignmentModel(
                    video_id=model.id,
                    category_id=str(category_id),
                )
                for category_id in category_ids
            ]
        )

    def _replace_tag_assignments(self, model: VideoModel, tag_ids: list[UUID]) -> None:
        model.tag_assignments.clear()
        self.session.flush()
        model.tag_assignments.extend(
            [
                VideoTagAssignmentModel(
                    video_id=model.id,
                    tag_id=str(tag_id),
                )
                for tag_id in dict.fromkeys(tag_ids)
            ]
        )

    def ready_clips(self, access, owner_id=None) -> list[ReadyClip]:
        # "ready" is media's VideoProcessingStatus.READY, a plain string here like the listing filter.
        conditions = [VideoModel.processing_status == "ready", access_condition(access)]
        if owner_id is not None:
            conditions.append(VideoModel.owner_id == str(owner_id))
        clips = self.session.execute(
            select(VideoModel.id, VideoModel.owner_id, VideoModel.created_at).where(*conditions)
        ).all()
        if not clips:
            return []
        categories: dict[str, set[UUID]] = {}
        ids = [clip_id for clip_id, _, _ in clips]
        for start in range(0, len(ids), 1000):  # keeps the IN list of one query bounded
            rows = self.session.execute(
                select(VideoCategoryAssignmentModel.video_id, VideoCategoryAssignmentModel.category_id).where(
                    VideoCategoryAssignmentModel.video_id.in_(ids[start : start + 1000])
                )
            )
            for video_id, category_id in rows:
                categories.setdefault(video_id, set()).add(UUID(category_id))
        return [
            ReadyClip(UUID(clip_id), UUID(owner), created_at, frozenset(categories.get(clip_id, ())))
            for clip_id, owner, created_at in clips
        ]

    def existing_ids(self, video_ids: set[UUID]) -> set[UUID]:
        if not video_ids:
            return set()
        rows = self.session.scalars(select(VideoModel.id).where(VideoModel.id.in_([str(i) for i in video_ids])))
        return {UUID(video_id) for video_id in rows}

    def visible_ids(self, access, video_ids: Iterable[UUID] | None = None) -> list[UUID]:
        statement = select(VideoModel.id).where(access_condition(access))
        if video_ids is not None:
            statement = statement.where(VideoModel.id.in_(_texts(video_ids)))
        return [UUID(video_id) for video_id in self.session.scalars(statement)]

    def titles(self, video_ids: Iterable[UUID]) -> dict[UUID, str]:
        rows = self.session.execute(select(VideoModel.id, VideoModel.title).where(VideoModel.id.in_(_texts(video_ids))))
        return {UUID(video_id): title for video_id, title in rows}

    def lock(self, video_ids: Iterable[UUID]) -> None:
        statement = select(VideoModel.id).where(VideoModel.id.in_(_texts(video_ids))).order_by(VideoModel.id)
        self.session.execute(statement.with_for_update()).all()

    def change_favorite_counts(self, video_ids: Iterable[UUID], by: int) -> None:
        changed = VideoModel.favorite_count + by
        self.session.execute(
            update(VideoModel)
            .where(VideoModel.id.in_(_texts(video_ids)))
            .values(favorite_count=case((changed > 0, changed), else_=0))
            .execution_options(synchronize_session=False)  # flush_changes expires what is loaded
        )
        flush_changes(self.session)


def _texts(video_ids: Iterable[UUID]) -> list[str]:
    return [str(video_id) for video_id in video_ids]


def get_video_model(session: Session, video_id: UUID) -> VideoModel | None:
    """Load a video row with every relationship the domain mapper needs.

    Why it exists: ``media`` writes the processing columns of the same row
    (B-086, step 0.5) and must load it exactly like ``videos`` does.
    """
    statement = (
        select(VideoModel)
        .where(VideoModel.id == str(video_id))
        .options(
            selectinload(VideoModel.category_assignments).selectinload(
                VideoCategoryAssignmentModel.category,
            ),
            selectinload(VideoModel.tag_assignments).selectinload(
                VideoTagAssignmentModel.tag,
            ),
            selectinload(VideoModel.variants),
            selectinload(VideoModel.processing_errors),
            selectinload(VideoModel.owner),
        )
    )

    return session.scalar(statement)
