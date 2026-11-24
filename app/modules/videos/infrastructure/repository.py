from __future__ import annotations

from datetime import datetime, time, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.modules.videos.domain.ports import (
    VIDEO_LIST_DEFAULT_SORT_BY,
    VideoListFilters,
    VideoListResult,
    VideoRepository,
)
from app.modules.videos.domain.video import (
    Video,
    VideoCreate,
    VideoProcessingResult,
    VideoProcessingStatus,
)
from app.modules.videos.infrastructure.mappers import video_create_to_model, video_model_to_domain
from app.modules.videos.infrastructure.models import (
    VideoCategoryAssignmentModel,
    VideoModel,
    VideoProcessingErrorModel,
    VideoTagAssignmentModel,
    VideoVariantModel,
)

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
        current_user_id: UUID | None,
        filters: VideoListFilters,
        limit: int,
        offset: int,
    ) -> VideoListResult:
        conditions = self._list_conditions(current_user_id, filters)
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
        models = self.session.scalars(statement).all()
        total = self.session.scalar(count_statement) or 0

        return VideoListResult(
            items=[video_model_to_domain(model) for model in models],
            total=total,
        )

    def list_by_processing_status(
        self,
        statuses: list[str],
    ) -> list[Video]:
        if not statuses:
            return []

        statement = (
            select(VideoModel)
            .where(VideoModel.processing_status.in_(statuses))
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
            .order_by(VideoModel.created_at.asc(), VideoModel.id.asc())
        )
        models = self.session.scalars(statement).all()

        return [video_model_to_domain(model) for model in models]

    def create(self, video: VideoCreate) -> Video:
        model = video_create_to_model(video)
        self.session.add(model)
        self.session.flush()

        self._replace_category_assignments(model, video.category_ids)
        self._replace_tag_assignments(model, video.tag_ids)

        video_id = UUID(model.id)
        self.session.commit()
        model = self._get_model(video_id)

        return video_model_to_domain(model)

    def mark_processing(self, video_id: UUID) -> Video | None:
        model = self._get_model(video_id)
        if model is None:
            return None

        model.processing_status = VideoProcessingStatus.PROCESSING.value
        self.session.commit()
        model = self._get_model(video_id)

        return video_model_to_domain(model)

    def mark_processed(
        self,
        video_id: UUID,
        result: VideoProcessingResult,
    ) -> Video | None:
        model = self._get_model(video_id)
        if model is None:
            return None

        model.processing_status = VideoProcessingStatus.READY.value
        model.width = result.width
        model.height = result.height
        model.aspect_ratio = result.aspect_ratio.value
        model.duration_seconds = result.duration_seconds
        model.source_created_at = result.source_created_at or model.source_created_at
        model.thumbnail_path = result.thumbnail_path
        model.variants.clear()
        self.session.flush()
        model.variants.extend(
            [
                VideoVariantModel(
                    video_id=model.id,
                    variant_type=variant.variant_type.value,
                    codec=variant.codec,
                    container=variant.container,
                    width=variant.width,
                    height=variant.height,
                    bitrate_kbps=variant.bitrate_kbps,
                    size_bytes=variant.size_bytes,
                    path=variant.path,
                )
                for variant in result.variants
            ]
        )
        self.session.commit()
        model = self._get_model(video_id)

        return video_model_to_domain(model)

    def mark_failed(
        self,
        video_id: UUID,
        *,
        error_type: str,
        error_message: str,
        job_id: str | None,
        duration_ms: float | None,
    ) -> Video | None:
        model = self._get_model(video_id)
        if model is None:
            return None

        model.processing_status = VideoProcessingStatus.FAILED.value
        model.processing_errors.append(
            VideoProcessingErrorModel(
                video_id=model.id,
                attempt=len(model.processing_errors) + 1,
                error_type=error_type,
                error_message=error_message,
                job_id=job_id,
                duration_ms=duration_ms,
            )
        )
        self.session.commit()
        model = self._get_model(video_id)

        return video_model_to_domain(model)

    def reset_processing(self, video_id: UUID) -> Video | None:
        model = self._get_model(video_id)
        if model is None:
            return None

        model.processing_status = VideoProcessingStatus.PENDING.value
        model.width = None
        model.height = None
        model.aspect_ratio = None
        model.duration_seconds = None
        model.source_created_at = None
        model.thumbnail_path = None
        model.variants.clear()
        self.session.commit()
        model = self._get_model(video_id)

        return video_model_to_domain(model)

    def update_metadata(
        self,
        video_id: UUID,
        *,
        title: str | None = None,
        description: str | None = None,
        is_registered_only: bool | None = None,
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
        if is_registered_only is not None:
            model.is_registered_only = is_registered_only
        if edited is not None:
            model.edited = edited
        if category_ids is not None:
            self._replace_category_assignments(model, category_ids)
        if tag_ids is not None:
            self._replace_tag_assignments(model, tag_ids)
        if source_created_at_set:
            model.source_created_at = source_created_at

        self.session.commit()
        model = self._get_model(video_id)

        return video_model_to_domain(model)

    def delete(self, video_id: UUID) -> bool:
        model = self._get_model(video_id)

        if model is None:
            return False

        self.session.delete(model)
        self.session.commit()

        return True

    def _get_model(self, video_id: UUID) -> VideoModel | None:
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

        return self.session.scalar(statement)

    def _list_conditions(
        self,
        current_user_id: UUID | None,
        filters: VideoListFilters,
    ) -> list:
        conditions = []
        if current_user_id is None:
            conditions.append(VideoModel.is_registered_only.is_(False))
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
