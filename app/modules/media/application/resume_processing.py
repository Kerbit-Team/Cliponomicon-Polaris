"""Ask again for the processing of clips that no flow is working on (step 1.8b)."""

from collections.abc import Collection
from uuid import UUID

from app.modules.media.domain.events import ProcessingRequested
from app.modules.media.domain.media import VideoProcessingStatus
from app.modules.media.domain.ports import MediaProcessingRepository
from app.shared.domain.messaging import Outbox
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)

UNFINISHED = (VideoProcessingStatus.PENDING, VideoProcessingStatus.PROCESSING)


class ResumeProcessing:
    """Why it exists:
        A clip left ``pending`` or ``processing`` without a flow would stay so
        forever, and «Reprocesar» refuses it (409): clips uploaded before V2,
        whose RQ jobs are gone, and clips whose flow died half way. Writing
        ``media.processing.requested`` starts a new processing flow for each.
        A clip that a running flow already handles is skipped, so running the
        command twice does not process anything twice. Ready and failed clips
        are never touched.
    """

    def __init__(self, media_repository: MediaProcessingRepository, outbox: Outbox, unit_of_work: UnitOfWork) -> None:
        self.media_repository = media_repository
        self.outbox = outbox
        self.unit_of_work = unit_of_work

    def execute(self, in_progress: Collection[UUID]) -> list[UUID]:
        """Returns the clips asked again; ``in_progress`` are those a running flow handles."""
        busy = set(in_progress)
        clips = self.media_repository.list_by_processing_status([status.value for status in UNFINISHED])
        resumed = [clip.id for clip in clips if clip.id not in busy]
        for clip_id in resumed:
            self.outbox.add(ProcessingRequested(clip_id=clip_id))
        self.unit_of_work.commit()
        logger.info("Clip processing resumed clips=%s skipped=%s", len(resumed), len(clips) - len(resumed))
        return resumed
