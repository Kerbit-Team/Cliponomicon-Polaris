from __future__ import annotations

from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload

from app.modules.media.domain.media import VideoProcessingResult, VideoProcessingStatus
from app.modules.media.domain.thumbnails import ThumbnailStatus
from app.modules.media.domain.ports import MediaProcessingRepository
from app.modules.media.infrastructure.models import VideoProcessingErrorModel, VideoVariantModel
from app.modules.videos.domain.video import Video
from app.modules.videos.infrastructure.mappers import video_model_to_domain
from app.modules.videos.infrastructure.models import (
    VideoCategoryAssignmentModel,
    VideoModel,
    VideoTagAssignmentModel,
)
from app.modules.videos.infrastructure.repository import get_video_model
from app.shared.infrastructure.db.unit_of_work import flush_changes


class SqlAlchemyMediaProcessingRepository(MediaProcessingRepository):
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_by_id(self, video_id: UUID) -> Video | None:
        model = get_video_model(self.session, video_id)
        return video_model_to_domain(model) if model is not None else None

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

    def mark_processing(self, video_id: UUID) -> Video | None:
        model = get_video_model(self.session, video_id)
        if model is None:
            return None

        model.processing_status = VideoProcessingStatus.PROCESSING.value
        flush_changes(self.session)
        model = get_video_model(self.session, video_id)

        return video_model_to_domain(model)

    def mark_processed(
        self,
        video_id: UUID,
        result: VideoProcessingResult,
    ) -> Video | None:
        model = get_video_model(self.session, video_id)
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
        flush_changes(self.session)
        model = get_video_model(self.session, video_id)

        return video_model_to_domain(model)

    def mark_failed(
        self,
        video_id: UUID,
        *,
        error_type: str,
        error_message: str,
        job_id: str | None,
        duration_ms: float | None,
        will_retry: bool = False,
    ) -> Video | None:
        model = get_video_model(self.session, video_id)
        if model is None:
            return None

        status = VideoProcessingStatus.PENDING if will_retry else VideoProcessingStatus.FAILED
        model.processing_status = status.value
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
        flush_changes(self.session)
        model = get_video_model(self.session, video_id)

        return video_model_to_domain(model)

    def reset_processing(self, video_id: UUID) -> Video | None:
        model = get_video_model(self.session, video_id)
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
        flush_changes(self.session)
        model = get_video_model(self.session, video_id)

        return video_model_to_domain(model)

    def request_thumbnail(self, video_id: UUID, request_id: UUID) -> None:
        self.session.execute(
            update(VideoModel)
            .where(VideoModel.id == str(video_id))
            .values(thumbnail_status=ThumbnailStatus.PENDING.value, thumbnail_error=None, thumbnail_request_id=str(request_id))
        )
        flush_changes(self.session)

    def finish_thumbnail(self, video_id: UUID, request_id: UUID, thumbnail_path: str) -> int | None:
        # One conditional UPDATE: a newer request that arrived meanwhile wins (plan answer).
        updated = self.session.execute(
            update(VideoModel)
            .where(VideoModel.id == str(video_id), VideoModel.thumbnail_request_id == str(request_id))
            .values(
                thumbnail_status=ThumbnailStatus.READY.value,
                thumbnail_error=None,
                thumbnail_request_id=None,  # done: the same order, repeated, finds nothing to do
                thumbnail_path=thumbnail_path,
                thumbnail_version=VideoModel.thumbnail_version + 1,
            )
        ).rowcount
        flush_changes(self.session)
        if not updated:
            return None
        return self.session.scalar(select(VideoModel.thumbnail_version).where(VideoModel.id == str(video_id)))

    def fail_thumbnail(self, video_id: UUID, request_id: UUID, error: str) -> bool:
        updated = self.session.execute(
            update(VideoModel)
            .where(VideoModel.id == str(video_id), VideoModel.thumbnail_request_id == str(request_id))
            .values(thumbnail_status=ThumbnailStatus.FAILED.value, thumbnail_error=error[:255], thumbnail_request_id=None)
        ).rowcount
        flush_changes(self.session)
        return bool(updated)
