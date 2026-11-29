from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from fastapi import Depends
from sqlalchemy.orm import Session

from app.modules.access.wiring import open_check_access
from app.modules.media.application.notify_clip_ready import NotifyClipReadyHandler
from app.modules.media.application.process_clip import ProcessClipHandler
from app.modules.media.application.process_video import ProcessVideo
from app.modules.media.application.worker_events import GetWorkerEvent, ListWorkerEvents
from app.modules.media.application.retry_processing import RetryVideoProcessing
from app.modules.media.application.thumbnails import ChangeThumbnailHandler, RequestThumbnail, ThumbnailServices
from app.modules.media.domain.operations import WorkerEventLog
from app.modules.media.domain.ports import (
    MediaProcessingRepository,
    VideoStorage,
    VideoTranscoder,
)
from app.modules.media.infrastructure.discord_webhook import DiscordWebhookNotifier
from app.modules.media.infrastructure.worker_events import SqlAlchemyWorkerEventLog
from app.modules.media.infrastructure.repository import SqlAlchemyMediaProcessingRepository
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
    NotifyClipReady,
    ProcessClip,
)
from app.shared.domain.jobs import JobRoute
from app.modules.media.public import DiscordSettings, ProcessingSettings, ThumbnailSettings, UploadSettings
from app.modules.settings.public import read_settings


def get_media_processing_repository(
    db: Session = Depends(get_db),
) -> MediaProcessingRepository:
    return SqlAlchemyMediaProcessingRepository(db)


def get_video_storage() -> VideoStorage:
    return LocalVideoStorage(limits=read_settings(UploadSettings))


def get_video_transcoder() -> VideoTranscoder:
    return FfmpegVideoTranscoder(
        timeout_seconds=lambda: read_settings(ProcessingSettings).job_timeout_seconds,
        default_thumbnail_at=lambda: read_settings(ThumbnailSettings).default_at_seconds,
    )


def get_clip_ready_notifier() -> DiscordWebhookNotifier:
    discord = read_settings(DiscordSettings)
    return DiscordWebhookNotifier(
        enabled=discord.enabled,
        webhook_url=discord.webhook_url.get_secret_value() if discord.webhook_url else None,
        public_clip_base_url=discord.public_clip_base_url,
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
    outbox: Outbox = Depends(get_outbox),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    audit_log: AuditLog = Depends(get_audit_log),
) -> RetryVideoProcessing:
    return RetryVideoProcessing(media_repository, video_storage, outbox, unit_of_work, audit_log)


def get_worker_event_log(db: Session = Depends(get_db)) -> WorkerEventLog:
    return SqlAlchemyWorkerEventLog(db)


def get_list_worker_events(
    worker_event_log: WorkerEventLog = Depends(get_worker_event_log),
) -> ListWorkerEvents:
    return ListWorkerEvents(worker_event_log)


@dataclass(frozen=True)
class MediaOperationsServices:
    list_worker_events: ListWorkerEvents
    get_worker_event: GetWorkerEvent


@contextmanager
def open_media_operations(session_factory: Callable[[], Session] | None = None) -> Iterator[MediaOperationsServices]:
    """Build the worker-event use cases on a session of their own, for the backoffice.

    Why it exists:
        Backoffice screens run outside ``Depends``. One session serves the
        whole action and is closed at the end; tests replace the whole helper.
    """
    with (session_factory or SessionLocal)() as session:
        worker_event_log = SqlAlchemyWorkerEventLog(session)
        yield MediaOperationsServices(
            list_worker_events=ListWorkerEvents(worker_event_log),
            get_worker_event=GetWorkerEvent(worker_event_log),
        )


def _delete_clip_files(order: DeleteClipFiles) -> None:
    DeleteClipFilesHandler(get_video_storage()).execute(order)


@contextmanager
def _open_process_video() -> Iterator[ProcessVideo]:
    with SessionLocal() as session:
        yield ProcessVideo(SqlAlchemyMediaProcessingRepository(session), get_video_transcoder(), SqlAlchemyUnitOfWork(session))


def _notify_clip_ready(order: NotifyClipReady) -> None:
    with SessionLocal() as session:
        NotifyClipReadyHandler(
            SqlAlchemyMediaProcessingRepository(session), get_clip_ready_notifier(), open_check_access(session)
        ).execute(order.clip_id)


def get_request_thumbnail(
    media_repository: MediaProcessingRepository = Depends(get_media_processing_repository),
    video_storage: VideoStorage = Depends(get_video_storage),
    outbox: Outbox = Depends(get_outbox),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    audit_log: AuditLog = Depends(get_audit_log),
) -> RequestThumbnail:
    return RequestThumbnail(
        media_repository, video_storage, outbox, unit_of_work, audit_log,
        lambda: read_settings(ThumbnailSettings).default_at_seconds,
        lambda: read_settings(ThumbnailSettings).max_image_mb * 1024 * 1024,
    )


@contextmanager
def _open_thumbnail_services() -> Iterator[ThumbnailServices]:
    from app.shared.infrastructure.messaging.outbox import SqlAlchemyOutbox

    with SessionLocal() as session:
        yield ThumbnailServices(
            SqlAlchemyMediaProcessingRepository(session), get_video_storage(), get_video_transcoder(),
            SqlAlchemyOutbox(session), SqlAlchemyUnitOfWork(session),
        )


# The orders media runs; app.bootstrap gives them to the job runner.
JOB_ROUTES = (
    JobRoute(DeleteClipFiles, _delete_clip_files),
    JobRoute(ProcessClip, ProcessClipHandler(_open_process_video).execute),
    JobRoute(NotifyClipReady, _notify_clip_ready),
    JobRoute(ExtractThumbnail, ChangeThumbnailHandler(_open_thumbnail_services).execute),
    JobRoute(NormalizeThumbnail, ChangeThumbnailHandler(_open_thumbnail_services).execute),
)
