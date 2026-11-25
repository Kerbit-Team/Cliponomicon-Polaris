"""Process a clip again from its original file (step 1.3c-2).

The rules used to be copied in two routes (``/videos/{id}/processing/retry``
and ``/admin/videos/{id}/processing/retry``); the backoffice uses them too.
"""

from uuid import UUID

from app.modules.media.domain.media import VideoProcessingStatus
from app.modules.media.domain.ports import MediaProcessingRepository, VideoProcessingQueue, VideoStorage
from app.shared.domain.actor import Actor
from app.shared.domain.audit import AuditEntry, AuditLog
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)

AUDIT_ACTION = "video.processing.retry"


class RetryProcessingError(Exception):
    """Base of the errors below; ``str(error)`` is the message the API answers."""


class RetryVideoNotFoundError(RetryProcessingError):
    def __init__(self) -> None:
        super().__init__("Video not found")


class VideoAlreadyProcessedError(RetryProcessingError):
    def __init__(self) -> None:
        super().__init__("Video processing is already complete")


class ProcessingQueueUnavailableError(RetryProcessingError):
    def __init__(self) -> None:
        super().__init__("Video processing queue is unavailable")


class RetryVideoProcessing:
    def __init__(
        self,
        media_repository: MediaProcessingRepository,
        video_storage: VideoStorage,
        video_processing_queue: VideoProcessingQueue,
        unit_of_work: UnitOfWork,
        audit_log: AuditLog,
    ) -> None:
        self.media_repository = media_repository
        self.video_storage = video_storage
        self.video_processing_queue = video_processing_queue
        self.unit_of_work = unit_of_work
        self.audit_log = audit_log

    def execute(self, video_id: UUID, actor: Actor):
        """Reset a clip that is not ready to «pending» and queue it again.

        Why it exists:
            A ready clip is never processed again. The generated files are
            deleted and the reset is saved before queueing, so the worker
            always finds the clip pending. The queue cannot be undone, so it
            goes after the commit; the audit entry is written once the outcome
            is known (``success``, or ``failed`` if the queue is down, with
            the clip left pending).

        Returns:
            The clip as it is after the reset.

        Raises:
            RetryVideoNotFoundError, VideoAlreadyProcessedError,
            ProcessingQueueUnavailableError.
        """
        video = self.media_repository.get_by_id(video_id)
        if video is None:
            raise RetryVideoNotFoundError()
        if video.processing_status == VideoProcessingStatus.READY:
            raise VideoAlreadyProcessedError()
        previous_status = video.processing_status.value

        self.video_storage.delete_processing_outputs(video_id)
        reset_video = self.media_repository.reset_processing(video_id)
        if reset_video is None:
            raise RetryVideoNotFoundError()
        self.unit_of_work.commit()

        try:
            self.video_processing_queue.enqueue(video_id, force=True)
        except Exception as error:
            logger.exception(
                "Failed to enqueue video processing retry video_id=%s requested_by=%s error_type=%s",
                video_id,
                actor.id,
                type(error).__name__,
            )
            self._audit(actor, video_id, "failed", {"previous_status": previous_status, "reason": type(error).__name__})
            raise ProcessingQueueUnavailableError() from error

        self._audit(actor, video_id, "success", {"previous_status": previous_status})
        logger.info(
            "Video processing retry enqueued video_id=%s requested_by=%s previous_status=%s",
            video_id,
            actor.id,
            previous_status,
        )
        return reset_video

    def _audit(self, actor: Actor, video_id: UUID, result: str, metadata: dict) -> None:
        self.audit_log.record(
            AuditEntry(
                actor_id=actor.id,
                actor_name=actor.display_name,
                action=AUDIT_ACTION,
                entity_type="video",
                entity_id=str(video_id),
                metadata=metadata,
                result=result,
            )
        )
        self.unit_of_work.commit()
