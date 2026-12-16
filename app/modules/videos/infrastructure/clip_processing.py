"""``ClipProcessing`` in SQL: the processing and thumbnail columns of ``videos``."""

from collections.abc import Callable, Iterable
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.modules.videos.domain.ports import ClipProcessing, ClipState, ProcessedClip
from app.modules.videos.domain.video import VideoAspectRatio, VideoProcessingStatus
from app.modules.videos.infrastructure.models import VideoModel
from app.shared.infrastructure.db.unit_of_work import flush_changes


class SqlAlchemyClipProcessing(ClipProcessing):
    def __init__(self, session: Session) -> None:
        self.session = session

    def state(self, video_id: UUID) -> ClipState | None:
        model = self.session.scalar(select(VideoModel).where(VideoModel.id == str(video_id)))
        if model is None:
            return None
        return ClipState(
            id=UUID(model.id),
            owner_id=UUID(model.owner_id),
            processing_status=VideoProcessingStatus(model.processing_status),
            duration_seconds=model.duration_seconds,
            thumbnail_request_id=UUID(model.thumbnail_request_id) if model.thumbnail_request_id else None,
        )

    def ids_with_status(self, statuses: Iterable[VideoProcessingStatus]) -> list[UUID]:
        rows = self.session.scalars(
            select(VideoModel.id)
            .where(VideoModel.processing_status.in_([status.value for status in statuses]))
            .order_by(VideoModel.created_at.asc(), VideoModel.id.asc())
        )
        return [UUID(video_id) for video_id in rows]

    def mark(self, video_id: UUID, status: VideoProcessingStatus) -> bool:
        return self._change(video_id, processing_status=status.value)

    def save_processed(self, video_id: UUID, processed: ProcessedClip) -> bool:
        values = dict(
            processing_status=VideoProcessingStatus.READY.value,
            width=processed.width,
            height=processed.height,
            aspect_ratio=VideoAspectRatio(processed.aspect_ratio).value,
            duration_seconds=processed.duration_seconds,
            thumbnail_path=processed.thumbnail_path,
        )
        if processed.source_created_at is not None:
            values["source_created_at"] = processed.source_created_at
        return self._change(video_id, **values)

    def reset(self, video_id: UUID) -> bool:
        return self._change(
            video_id,
            processing_status=VideoProcessingStatus.PENDING.value,
            width=None,
            height=None,
            aspect_ratio=None,
            duration_seconds=None,
            source_created_at=None,
            thumbnail_path=None,
        )

    def request_thumbnail(self, video_id: UUID, request_id: UUID) -> None:
        self._change(video_id, thumbnail_status="pending", thumbnail_error=None, thumbnail_request_id=str(request_id))

    def finish_thumbnail(self, video_id: UUID, request_id: UUID, thumbnail_path: str) -> int | None:
        # One conditional UPDATE: a newer request that arrived meanwhile wins (B-074).
        finished = self._change(
            video_id,
            VideoModel.thumbnail_request_id == str(request_id),
            thumbnail_status="ready",
            thumbnail_error=None,
            thumbnail_request_id=None,  # done: the same order, repeated, finds nothing to do
            thumbnail_path=thumbnail_path,
            thumbnail_version=VideoModel.thumbnail_version + 1,
        )
        if not finished:
            return None
        return self.session.scalar(select(VideoModel.thumbnail_version).where(VideoModel.id == str(video_id)))

    def fail_thumbnail(self, video_id: UUID, request_id: UUID, error: str) -> bool:
        return self._change(
            video_id,
            VideoModel.thumbnail_request_id == str(request_id),
            thumbnail_status="failed",
            thumbnail_error=error[:255],
            thumbnail_request_id=None,
        )

    def measure_files(self, video_id: UUID, size_of: Callable[[UUID], int]) -> bool:
        locked = self.session.scalar(select(VideoModel.id).where(VideoModel.id == str(video_id)).with_for_update())
        if locked is None:
            return False
        return self._change(video_id, storage_bytes=size_of(video_id), updated_at=VideoModel.updated_at)

    def _change(self, video_id: UUID, *conditions, **values) -> bool:
        changed = self.session.execute(
            update(VideoModel)
            .where(VideoModel.id == str(video_id), *conditions)
            .values(**values)
            .execution_options(synchronize_session=False)  # flush_changes expires what is loaded
        ).rowcount
        flush_changes(self.session)
        return bool(changed)
