from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import Depends
from sqlalchemy.orm import Session

from app.modules.media.application.process_clip import ProcessClipHandler
from app.modules.media.application.process_video import ProcessVideo
from app.modules.media.application.retry_processing import RetryVideoProcessing
from app.modules.media.application.thumbnails import ChangeThumbnailHandler, RequestThumbnail, ThumbnailServices
from app.modules.media.domain.ports import (
    FilesOfClips,
    ProcessingRecords,
    VideoStorage,
    VideoTranscoder,
)
from app.modules.media.infrastructure.repository import SqlAlchemyFilesOfClips, SqlAlchemyProcessingRecords
from app.modules.media.infrastructure.video_storage import LocalVideoStorage
from app.modules.media.infrastructure.video_transcoder import FfmpegVideoTranscoder
from app.shared.infrastructure.db.session import SessionLocal, get_db
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.domain.audit import AuditLog
from app.shared.domain.messaging import Outbox
from app.shared.wiring import get_audit_log, get_outbox, get_unit_of_work
from app.modules.media.application.delete_clip_files import DeleteClipFilesHandler
from app.modules.media.domain.jobs import (
    DeleteClipFiles,
    ExtractThumbnail,
    NormalizeThumbnail,
    ProcessClip,
)
from app.shared.domain.jobs import JobRoute
from app.modules.media.public import ProcessingSettings, ThumbnailSettings, UploadSettings
from app.modules.settings.public import read_settings
from app.modules.access.public import CheckAccess, LinkGrant
from app.modules.access.wiring import get_check_access, get_link_grant
from app.modules.videos.domain.ports import VideoRepository
from app.modules.videos.infrastructure.clip_processing import SqlAlchemyClipProcessing
from app.modules.videos.infrastructure.repository import SqlAlchemyVideoRepository
from app.modules.videos.public import ClipProcessing, GetVideo


# The clips of videos. Built here and not with the dependencies of videos.wiring, which imports this module.


def get_clip_repository(db: Session = Depends(get_db)) -> VideoRepository:
    return SqlAlchemyVideoRepository(db)


def get_clip_processing(db: Session = Depends(get_db)) -> ClipProcessing:
    return SqlAlchemyClipProcessing(db)


def get_get_video(
    clips: VideoRepository = Depends(get_clip_repository), check_access: CheckAccess = Depends(get_check_access)
) -> GetVideo:
    return GetVideo(clips, check_access)


get_grant_of_link = get_link_grant  # the routes reach access's dependency through this wiring


def get_get_video_by_link(
    clips: VideoRepository = Depends(get_clip_repository), grant: LinkGrant = Depends(get_link_grant)
) -> GetVideo:
    """``GetVideo`` that asks a temporary link instead of the ACL (B-069)."""
    return GetVideo(clips, grant)


def get_processing_records(db: Session = Depends(get_db)) -> ProcessingRecords:
    return SqlAlchemyProcessingRecords(db)


def get_files_of_clips(db: Session = Depends(get_db)) -> FilesOfClips:
    return SqlAlchemyFilesOfClips(db)


def get_video_storage() -> VideoStorage:
    return LocalVideoStorage(limits=read_settings(UploadSettings))


def get_video_transcoder() -> VideoTranscoder:
    return FfmpegVideoTranscoder(
        timeout_seconds=lambda: read_settings(ProcessingSettings).job_timeout_seconds,
        default_thumbnail_at=lambda: read_settings(ThumbnailSettings).default_at_seconds,
    )


def get_retry_video_processing(
    clips: ClipProcessing = Depends(get_clip_processing),
    records: ProcessingRecords = Depends(get_processing_records),
    video_storage: VideoStorage = Depends(get_video_storage),
    outbox: Outbox = Depends(get_outbox),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    audit_log: AuditLog = Depends(get_audit_log),
) -> RetryVideoProcessing:
    return RetryVideoProcessing(clips, records, video_storage, outbox, unit_of_work, audit_log)


def _delete_clip_files(order: DeleteClipFiles) -> None:
    DeleteClipFilesHandler(get_video_storage()).execute(order)


@contextmanager
def _open_process_video() -> Iterator[ProcessVideo]:
    with SessionLocal() as session:
        yield ProcessVideo(
            SqlAlchemyClipProcessing(session), SqlAlchemyProcessingRecords(session), get_video_transcoder(),
            get_video_storage(), SqlAlchemyUnitOfWork(session),
        )


def get_request_thumbnail(
    clips: ClipProcessing = Depends(get_clip_processing),
    video_storage: VideoStorage = Depends(get_video_storage),
    outbox: Outbox = Depends(get_outbox),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    audit_log: AuditLog = Depends(get_audit_log),
) -> RequestThumbnail:
    return RequestThumbnail(
        clips, video_storage, outbox, unit_of_work, audit_log,
        lambda: read_settings(ThumbnailSettings).default_at_seconds,
        lambda: read_settings(ThumbnailSettings).max_image_mb * 1024 * 1024,
    )


@contextmanager
def _open_thumbnail_services() -> Iterator[ThumbnailServices]:
    from app.shared.infrastructure.messaging.outbox import SqlAlchemyOutbox

    with SessionLocal() as session:
        yield ThumbnailServices(
            SqlAlchemyClipProcessing(session), get_video_storage(), get_video_transcoder(),
            SqlAlchemyOutbox(session), SqlAlchemyUnitOfWork(session),
        )


# The orders media runs; app.bootstrap gives them to the job runner.
JOB_ROUTES = (
    JobRoute(DeleteClipFiles, _delete_clip_files),
    JobRoute(ProcessClip, ProcessClipHandler(_open_process_video).execute),
    JobRoute(ExtractThumbnail, ChangeThumbnailHandler(_open_thumbnail_services).execute),
    JobRoute(NormalizeThumbnail, ChangeThumbnailHandler(_open_thumbnail_services).execute),
)
