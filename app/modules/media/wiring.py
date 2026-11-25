from fastapi import Depends
from sqlalchemy.orm import Session

from app.modules.media.application.process_video import ProcessVideo
from app.modules.media.application.retry_processing import RetryVideoProcessing
from app.modules.media.domain.ports import (
    MediaProcessingRepository,
    VideoProcessingQueue,
    VideoStorage,
    VideoTranscoder,
)
from app.modules.media.infrastructure.queue import RqVideoProcessingQueue
from app.modules.media.infrastructure.repository import SqlAlchemyMediaProcessingRepository
from app.modules.media.infrastructure.video_storage import LocalVideoStorage
from app.modules.media.infrastructure.video_transcoder import FfmpegVideoTranscoder
from app.shared.infrastructure.db.session import get_db
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.domain.audit import AuditLog
from app.shared.wiring import get_audit_log, get_unit_of_work
from app.modules.media.public import ProcessingSettings, UploadSettings
from app.modules.settings.public import read_settings


def get_media_processing_repository(
    db: Session = Depends(get_db),
) -> MediaProcessingRepository:
    return SqlAlchemyMediaProcessingRepository(db)


def get_video_storage() -> VideoStorage:
    return LocalVideoStorage(limits=read_settings(UploadSettings))


def get_video_transcoder() -> VideoTranscoder:
    return FfmpegVideoTranscoder()


def get_video_processing_queue() -> VideoProcessingQueue:
    processing = read_settings(ProcessingSettings)
    return RqVideoProcessingQueue(
        max_retries=processing.max_retries,
        job_timeout_seconds=processing.job_timeout_seconds,
    )


def get_process_video(
    media_repository: MediaProcessingRepository = Depends(get_media_processing_repository),
    video_transcoder: VideoTranscoder = Depends(get_video_transcoder),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
) -> ProcessVideo:
    return ProcessVideo(media_repository, video_transcoder, unit_of_work)


def get_retry_video_processing(
    media_repository: MediaProcessingRepository = Depends(get_media_processing_repository),
    video_storage: VideoStorage = Depends(get_video_storage),
    video_processing_queue: VideoProcessingQueue = Depends(get_video_processing_queue),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    audit_log: AuditLog = Depends(get_audit_log),
) -> RetryVideoProcessing:
    return RetryVideoProcessing(media_repository, video_storage, video_processing_queue, unit_of_work, audit_log)
