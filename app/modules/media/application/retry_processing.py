"""Process a clip again from its original file (step 1.3c-2).

The rules used to be copied in two routes (``/videos/{id}/processing/retry``
and ``/admin/videos/{id}/processing/retry``); the backoffice uses them too.
"""

from uuid import UUID

from app.modules.media.domain.events import ProcessingRequested
from app.modules.media.domain.media import VideoProcessingStatus
from app.modules.media.domain.ports import MediaProcessingRepository, VideoStorage
from app.shared.domain.actor import Actor
from app.shared.domain.audit import AuditEntry, AuditLog
from app.shared.domain.messaging import Outbox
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


class VideoNotFailedError(RetryProcessingError):
    """The clip is pending or processing: its flow is still working (or will retry)."""

    def __init__(self) -> None:
        super().__init__("Video processing is still in progress")


class RetryVideoProcessing:
    def __init__(
        self,
        media_repository: MediaProcessingRepository,
        video_storage: VideoStorage,
        outbox: Outbox,
        unit_of_work: UnitOfWork,
        audit_log: AuditLog,
    ) -> None:
        self.media_repository = media_repository
        self.video_storage = video_storage
        self.outbox = outbox
        self.unit_of_work = unit_of_work
        self.audit_log = audit_log

    def execute(self, video_id: UUID, actor: Actor):
        """Reset a failed clip to «pending» and ask for it to be processed again.

        Why it exists:
            Only a failed clip: a pending or processing one still has a flow
            working on it (or about to retry), and a second flow would run two
            FFmpeg on the same files. The reset, the ``media.processing.requested``
            event (which starts the processing flow) and the audit entry are
            saved together, so the flow always finds the clip pending.

        Returns:
            The clip as it is after the reset.

        Raises:
            RetryVideoNotFoundError, VideoAlreadyProcessedError, VideoNotFailedError.
        """
        video = self.media_repository.get_by_id(video_id)
        if video is None:
            raise RetryVideoNotFoundError()
        if video.processing_status == VideoProcessingStatus.READY:
            raise VideoAlreadyProcessedError()
        if video.processing_status != VideoProcessingStatus.FAILED:
            raise VideoNotFailedError()

        self.video_storage.delete_processing_outputs(video_id)
        reset_video = self.media_repository.reset_processing(video_id)
        if reset_video is None:
            raise RetryVideoNotFoundError()
        self.outbox.add(ProcessingRequested(clip_id=video_id))
        self.audit_log.record(
            AuditEntry(
                actor_id=actor.id,
                actor_name=actor.display_name,
                action=AUDIT_ACTION,
                entity_type="video",
                entity_id=str(video_id),
                metadata={"previous_status": VideoProcessingStatus.FAILED.value},
                result="success",
            )
        )
        self.unit_of_work.commit()
        logger.info("Video processing requested again video_id=%s requested_by=%s", video_id, actor.id)
        return reset_video
