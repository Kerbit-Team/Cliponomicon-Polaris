from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from fastapi import Depends
from sqlalchemy.orm import Session

from app.modules.media.application.notify_clip_ready import NotifyClipReadyHandler
from app.modules.media.application.process_clip import ProcessClipHandler
from app.modules.media.application.process_video import ProcessVideo
from app.modules.media.application.queue_operations import (
    ClearFailedJobs,
    DeleteQueueJob,
    GetQueueSummary,
    GetWorkerEvent,
    ListQueueJobs,
    ListWorkerEvents,
    RequeueQueueJob,
)
from app.modules.media.application.retry_processing import RetryVideoProcessing
from app.modules.media.domain.operations import ProcessingQueueAdmin, WorkerEventLog
from app.modules.media.domain.ports import (
    MediaProcessingRepository,
    VideoStorage,
    VideoTranscoder,
)
from app.modules.media.infrastructure.discord_webhook import DiscordWebhookNotifier
from app.modules.media.infrastructure.queue_admin import RqProcessingQueueAdmin
from app.modules.media.infrastructure.worker_events import SqlAlchemyWorkerEventLog
from app.modules.media.infrastructure.repository import SqlAlchemyMediaProcessingRepository
from app.modules.media.infrastructure.video_storage import LocalVideoStorage
from app.modules.media.infrastructure.video_transcoder import FfmpegVideoTranscoder
from app.shared.infrastructure.audit import SqlAlchemyAuditLog
from app.shared.infrastructure.db.session import SessionLocal, get_db
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.domain.audit import AuditLog
from app.shared.domain.messaging import Outbox
from app.shared.wiring import get_audit_log, get_outbox, get_unit_of_work
from app.modules.media.application.delete_clip_files import DeleteClipFilesHandler
from app.modules.media.domain.jobs import DeleteClipFiles, NotifyClipReady, ProcessClip
from app.shared.domain.jobs import JobRoute
from app.modules.media.public import DiscordSettings, ProcessingSettings, UploadSettings
from app.modules.settings.public import read_settings


def get_media_processing_repository(
    db: Session = Depends(get_db),
) -> MediaProcessingRepository:
    return SqlAlchemyMediaProcessingRepository(db)


def get_video_storage() -> VideoStorage:
    return LocalVideoStorage(limits=read_settings(UploadSettings))


def get_video_transcoder() -> VideoTranscoder:
    return FfmpegVideoTranscoder(timeout_seconds=lambda: read_settings(ProcessingSettings).job_timeout_seconds)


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


def get_processing_queue_admin() -> ProcessingQueueAdmin:
    return RqProcessingQueueAdmin()


def get_worker_event_log(db: Session = Depends(get_db)) -> WorkerEventLog:
    return SqlAlchemyWorkerEventLog(db)


def get_list_queue_jobs(
    queue_admin: ProcessingQueueAdmin = Depends(get_processing_queue_admin),
) -> ListQueueJobs:
    return ListQueueJobs(queue_admin)


def get_requeue_queue_job(
    queue_admin: ProcessingQueueAdmin = Depends(get_processing_queue_admin),
    worker_event_log: WorkerEventLog = Depends(get_worker_event_log),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    audit_log: AuditLog = Depends(get_audit_log),
) -> RequeueQueueJob:
    return RequeueQueueJob(queue_admin, worker_event_log, unit_of_work, audit_log)


def get_delete_queue_job(
    queue_admin: ProcessingQueueAdmin = Depends(get_processing_queue_admin),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    audit_log: AuditLog = Depends(get_audit_log),
) -> DeleteQueueJob:
    return DeleteQueueJob(queue_admin, unit_of_work, audit_log)


def get_clear_failed_jobs(
    queue_admin: ProcessingQueueAdmin = Depends(get_processing_queue_admin),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    audit_log: AuditLog = Depends(get_audit_log),
) -> ClearFailedJobs:
    return ClearFailedJobs(queue_admin, unit_of_work, audit_log)


def get_list_worker_events(
    worker_event_log: WorkerEventLog = Depends(get_worker_event_log),
) -> ListWorkerEvents:
    return ListWorkerEvents(worker_event_log)


@dataclass(frozen=True)
class MediaOperationsServices:
    list_queue_jobs: ListQueueJobs
    requeue_queue_job: RequeueQueueJob
    delete_queue_job: DeleteQueueJob
    clear_failed_jobs: ClearFailedJobs
    list_worker_events: ListWorkerEvents
    get_worker_event: GetWorkerEvent
    queue_summary: GetQueueSummary


@contextmanager
def open_media_operations(session_factory: Callable[[], Session] | None = None) -> Iterator[MediaOperationsServices]:
    """Build the queue and worker-event use cases on a session of their own, for the backoffice.

    Why it exists:
        Backoffice screens run outside ``Depends``. One session serves the
        whole action and is closed at the end; tests replace the whole helper.
    """
    with (session_factory or SessionLocal)() as session:
        queue_admin = get_processing_queue_admin()
        worker_event_log = SqlAlchemyWorkerEventLog(session)
        unit_of_work = SqlAlchemyUnitOfWork(session)
        audit_log = SqlAlchemyAuditLog(session)
        yield MediaOperationsServices(
            list_queue_jobs=ListQueueJobs(queue_admin),
            requeue_queue_job=RequeueQueueJob(queue_admin, worker_event_log, unit_of_work, audit_log),
            delete_queue_job=DeleteQueueJob(queue_admin, unit_of_work, audit_log),
            clear_failed_jobs=ClearFailedJobs(queue_admin, unit_of_work, audit_log),
            list_worker_events=ListWorkerEvents(worker_event_log),
            get_worker_event=GetWorkerEvent(worker_event_log),
            queue_summary=GetQueueSummary(queue_admin),
        )


def _delete_clip_files(order: DeleteClipFiles) -> None:
    DeleteClipFilesHandler(get_video_storage()).execute(order)


@contextmanager
def _open_process_video() -> Iterator[ProcessVideo]:
    with SessionLocal() as session:
        yield ProcessVideo(SqlAlchemyMediaProcessingRepository(session), get_video_transcoder(), SqlAlchemyUnitOfWork(session))


def _notify_clip_ready(order: NotifyClipReady) -> None:
    with SessionLocal() as session:
        NotifyClipReadyHandler(SqlAlchemyMediaProcessingRepository(session), get_clip_ready_notifier()).execute(order.clip_id)


# The orders media runs; app.bootstrap gives them to the job runner.
JOB_ROUTES = (
    JobRoute(DeleteClipFiles, _delete_clip_files),
    JobRoute(ProcessClip, ProcessClipHandler(_open_process_video).execute),
    JobRoute(NotifyClipReady, _notify_clip_ready),
)
