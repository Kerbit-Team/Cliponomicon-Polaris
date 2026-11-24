from time import perf_counter
from uuid import UUID

from app.modules.media.domain.media import VideoProcessingStatus
from app.modules.media.domain.ports import MediaProcessingRepository, VideoTranscoder
from app.modules.videos.domain.video import Video
from app.shared.infrastructure.logging import get_logger
from app.shared.domain.unit_of_work import UnitOfWork


logger = get_logger(__name__)


class ProcessVideo:
    def __init__(
        self,
        media_repository: MediaProcessingRepository,
        video_transcoder: VideoTranscoder,
        unit_of_work: UnitOfWork,
    ) -> None:
        self.media_repository = media_repository
        self.video_transcoder = video_transcoder
        self.unit_of_work = unit_of_work

    def execute(
        self,
        video_id: UUID,
        *,
        raise_on_error: bool = False,
        job_id: str | None = None,
    ) -> Video | None:
        started_at = perf_counter()
        previous_video = self.media_repository.get_by_id(video_id)
        processing_video = self.media_repository.mark_processing(video_id)
        self.unit_of_work.commit()
        if processing_video is None:
            logger.warning("Video processing skipped reason=not_found video_id=%s", video_id)
            return None
        previous_status = (
            previous_video.processing_status.value
            if previous_video is not None
            else VideoProcessingStatus.PENDING.value
        )

        logger.info(
            "Video processing started video_id=%s owner_id=%s username=%s "
            "previous_status=%s new_status=%s",
            video_id,
            processing_video.owner_id,
            processing_video.owner.username if processing_video.owner is not None else "-",
            previous_status,
            VideoProcessingStatus.PROCESSING.value,
        )
        try:
            result = self.video_transcoder.transcode(video_id)
        except Exception as error:
            duration_ms = (perf_counter() - started_at) * 1000
            failed_video = self.media_repository.mark_failed(
                video_id,
                error_type=type(error).__name__,
                error_message=str(error),
                job_id=job_id,
                duration_ms=duration_ms,
            )
            self.unit_of_work.commit()
            logger.exception(
                "Video processing failed video_id=%s owner_id=%s username=%s "
                "previous_status=%s new_status=%s duration_ms=%.2f error_type=%s",
                video_id,
                processing_video.owner_id,
                processing_video.owner.username if processing_video.owner is not None else "-",
                VideoProcessingStatus.PROCESSING.value,
                VideoProcessingStatus.FAILED.value,
                duration_ms,
                type(error).__name__,
            )
            if raise_on_error:
                raise
            return failed_video

        processed_video = self.media_repository.mark_processed(video_id, result)
        self.unit_of_work.commit()
        duration_ms = (perf_counter() - started_at) * 1000
        logger.info(
            "Video processing completed video_id=%s owner_id=%s username=%s "
            "previous_status=%s new_status=%s duration_ms=%.2f width=%s height=%s "
            "variants=%s",
            video_id,
            processing_video.owner_id,
            processing_video.owner.username if processing_video.owner is not None else "-",
            VideoProcessingStatus.PROCESSING.value,
            VideoProcessingStatus.READY.value,
            duration_ms,
            result.width,
            result.height,
            len(result.variants),
        )
        return processed_video
