"""Process a clip again from its original file (step 1.3c-2).

The rules used to be copied in two routes (``/videos/{id}/processing/retry``
and ``/admin/videos/{id}/processing/retry``); the backoffice uses them too.
"""

from uuid import UUID

from app.modules.media.domain.events import ProcessingRequested
from app.modules.videos.public import ClipProcessing, VideoProcessingStatus
from app.modules.media.domain.ports import ProcessingRecords, VideoStorage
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
        clips: ClipProcessing,
        records: ProcessingRecords,
        video_storage: VideoStorage,
        outbox: Outbox,
        unit_of_work: UnitOfWork,
        audit_log: AuditLog,
    ) -> None:
        self.clips = clips
        self.records = records
        self.video_storage = video_storage
        self.outbox = outbox
        self.unit_of_work = unit_of_work
        self.audit_log = audit_log

    def execute(self, video_id: UUID, actor: Actor) -> None:
        """Reset a failed clip to «pending» and ask for it to be processed again.

        Why it exists:
            Only a failed clip: a pending or processing one still has a flow
            working on it (or about to retry), and a second flow would run two
            FFmpeg on the same files. The reset, the ``media.processing.requested``
            event (which starts the processing flow) and the audit entry are
            saved together, so the flow always finds the clip pending.

        Raises:
            RetryVideoNotFoundError, VideoAlreadyProcessedError, VideoNotFailedError.
        """
        clip = self.clips.state(video_id)
        if clip is None:
            raise RetryVideoNotFoundError()
        if clip.processing_status == VideoProcessingStatus.READY:
            raise VideoAlreadyProcessedError()
        if clip.processing_status != VideoProcessingStatus.FAILED:
            raise VideoNotFailedError()

        self.video_storage.delete_processing_outputs(video_id)
        if not self.clips.reset(video_id):
            raise RetryVideoNotFoundError()
        self.records.replace_variants(video_id, [])
        self.clips.measure_files(video_id, self.video_storage.size_of)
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
