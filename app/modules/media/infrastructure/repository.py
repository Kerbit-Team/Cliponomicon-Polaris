from __future__ import annotations

from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.modules.media.domain.media import ClipFiles, VideoVariantCreate
from app.modules.media.domain.ports import FilesOfClips, ProcessingRecords
from app.modules.media.infrastructure.mappers import (
    video_processing_error_model_to_domain,
    video_variant_model_to_domain,
)
from app.modules.media.infrastructure.models import VideoProcessingErrorModel, VideoVariantModel
from app.shared.infrastructure.db.unit_of_work import flush_changes


class SqlAlchemyProcessingRecords(ProcessingRecords):
    def __init__(self, session: Session) -> None:
        self.session = session

    def replace_variants(self, video_id: UUID, variants: list[VideoVariantCreate]) -> None:
        self.session.execute(delete(VideoVariantModel).where(VideoVariantModel.video_id == str(video_id)))
        self.session.add_all(
            [
                VideoVariantModel(
                    video_id=str(video_id),
                    variant_type=variant.variant_type.value,
                    codec=variant.codec,
                    container=variant.container,
                    width=variant.width,
                    height=variant.height,
                    bitrate_kbps=variant.bitrate_kbps,
                    size_bytes=variant.size_bytes,
                    path=variant.path,
                )
                for variant in variants
            ]
        )
        flush_changes(self.session)

    def add_error(
        self, video_id: UUID, *, error_type: str, error_message: str, job_id: str | None, duration_ms: float | None
    ) -> None:
        last_attempt = self.session.scalar(
            select(func.max(VideoProcessingErrorModel.attempt)).where(
                VideoProcessingErrorModel.video_id == str(video_id)
            )
        )
        self.session.add(
            VideoProcessingErrorModel(
                video_id=str(video_id),
                attempt=(last_attempt or 0) + 1,
                error_type=error_type,
                error_message=error_message,
                job_id=job_id,
                duration_ms=duration_ms,
            )
        )
        flush_changes(self.session)


class SqlAlchemyFilesOfClips(FilesOfClips):
    def __init__(self, session: Session) -> None:
        self.session = session

    def read(self, video_ids: list[UUID]) -> dict[UUID, ClipFiles]:
        if not video_ids:
            return {}
        ids = [str(video_id) for video_id in video_ids]
        variants: dict[str, list] = {}
        for model in self.session.scalars(
            select(VideoVariantModel).where(VideoVariantModel.video_id.in_(ids)).order_by(VideoVariantModel.id)
        ):
            variants.setdefault(model.video_id, []).append(video_variant_model_to_domain(model))
        last = (
            select(VideoProcessingErrorModel.video_id, func.max(VideoProcessingErrorModel.attempt).label("attempt"))
            .where(VideoProcessingErrorModel.video_id.in_(ids))
            .group_by(VideoProcessingErrorModel.video_id)
            .subquery()
        )
        errors = {
            model.video_id: video_processing_error_model_to_domain(model)
            for model in self.session.scalars(
                select(VideoProcessingErrorModel).join(
                    last,
                    (VideoProcessingErrorModel.video_id == last.c.video_id)
                    & (VideoProcessingErrorModel.attempt == last.c.attempt),
                )
            )
        }
        return {
            UUID(video_id): ClipFiles(variants.get(video_id, []), errors.get(video_id))
            for video_id in variants.keys() | errors.keys()
        }
