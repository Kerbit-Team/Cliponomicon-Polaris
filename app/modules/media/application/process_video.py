from time import perf_counter
from uuid import UUID

from app.modules.media.domain.media import PermanentProcessingError
from app.modules.videos.public import ClipProcessing, ProcessedClip, VideoProcessingStatus
from app.modules.media.domain.ports import ProcessingRecords, VideoTranscoder
from app.shared.infrastructure.logging import get_logger
from app.shared.domain.unit_of_work import UnitOfWork


logger = get_logger(__name__)


class ProcessVideo:
    """Turn a clip's original into its variants and thumbnail, saving each state change on its own.

    Why it exists:
        The «processing» state must be visible while FFmpeg works, so each
        change is committed at once. An order may arrive twice (the runner died
        before saving its result), so a clip that is already ready is left as
        it is. A failure is recorded every time; the clip is «failed» when it is
        permanent (``PermanentProcessingError``) or on the last attempt, and
        back to «pending» while the orchestrator will retry it. The status is
        kept by ``videos`` and the variants and errors by ``media``, always in
        the same commit (B-101).

    Returns:
        The status the clip is left in; ``None`` if there is no such clip.

    Raises:
        The transcoder's error, when ``raise_on_error`` (the job runner
        reports it to the orchestrator).
    """

    def __init__(
        self,
        clips: ClipProcessing,
        records: ProcessingRecords,
        video_transcoder: VideoTranscoder,
        unit_of_work: UnitOfWork,
    ) -> None:
        self.clips = clips
        self.records = records
        self.video_transcoder = video_transcoder
        self.unit_of_work = unit_of_work

    def execute(
        self,
        video_id: UUID,
        *,
        raise_on_error: bool = False,
        job_id: str | None = None,
        last_attempt: bool = True,
    ) -> VideoProcessingStatus | None:
        started_at = perf_counter()
        clip = self.clips.state(video_id)
        if clip is not None and clip.processing_status == VideoProcessingStatus.READY:
            logger.info("Video processing skipped reason=already_ready video_id=%s", video_id)
            return clip.processing_status
        found = clip is not None and self.clips.mark(video_id, VideoProcessingStatus.PROCESSING)
        self.unit_of_work.commit()
        if not found:
            logger.warning("Video processing skipped reason=not_found video_id=%s", video_id)
            return None
        username = clip.owner_username or "-"

        logger.info(
            "Video processing started video_id=%s owner_id=%s username=%s "
            "previous_status=%s new_status=%s",
            video_id,
            clip.owner_id,
            username,
            clip.processing_status.value,
            VideoProcessingStatus.PROCESSING.value,
        )
        try:
            result = self.video_transcoder.transcode(video_id)
        except Exception as error:
            duration_ms = (perf_counter() - started_at) * 1000
            will_retry = not last_attempt and not isinstance(error, PermanentProcessingError)
            new_status = VideoProcessingStatus.PENDING if will_retry else VideoProcessingStatus.FAILED
            found = self.clips.mark(video_id, new_status)
            if found:
                self.records.add_error(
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
                clip.owner_id,
                username,
                VideoProcessingStatus.PROCESSING.value,
                new_status.value,
                duration_ms,
                type(error).__name__,
            )
            if raise_on_error:
                raise
            return new_status if found else None

        found = self.clips.save_processed(
            video_id,
            ProcessedClip(
                width=result.width,
                height=result.height,
                aspect_ratio=result.aspect_ratio,
                duration_seconds=result.duration_seconds,
                source_created_at=result.source_created_at,
                thumbnail_path=result.thumbnail_path,
            ),
        )
        if found:  # it may have been deleted while FFmpeg worked
            self.records.replace_variants(video_id, result.variants)
        self.unit_of_work.commit()
        duration_ms = (perf_counter() - started_at) * 1000
        logger.info(
            "Video processing completed video_id=%s owner_id=%s username=%s "
            "previous_status=%s new_status=%s duration_ms=%.2f width=%s height=%s "
            "variants=%s",
            video_id,
            clip.owner_id,
            username,
            VideoProcessingStatus.PROCESSING.value,
            VideoProcessingStatus.READY.value,
            duration_ms,
            result.width,
            result.height,
            len(result.variants),
        )
        return VideoProcessingStatus.READY if found else None
