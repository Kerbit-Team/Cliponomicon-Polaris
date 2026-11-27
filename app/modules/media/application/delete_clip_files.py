from app.modules.media.domain.jobs import DeleteClipFiles
from app.modules.media.domain.ports import VideoStorage
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)


class DeleteClipFilesHandler:
    """Runs ``media.files.delete`` (step 1.6b).

    Why it exists:
        A clip's files used to be deleted in the request, after the commit; a
        failure only left a log line. As a job, a failure is retried by the
        orchestrator and, when retries run out, stays visible as a dead flow.
        Deleting files that are already gone does nothing, so a repeat is safe.
    """

    def __init__(self, storage: VideoStorage) -> None:
        self.storage = storage

    def execute(self, order: DeleteClipFiles) -> None:
        self.storage.delete_video_files(order.clip_id)
        logger.info("Clip files deleted video_id=%s", order.clip_id)
