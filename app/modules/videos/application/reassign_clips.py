"""Moving clips to another owner when two accounts are merged (B-082, decision 40)."""

from uuid import UUID

from app.modules.videos.domain.ports import VideoRepository
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)


class ReassignClipsOfUser:
    """Runs ``videos.clips.reassign``. Repeating it moves nothing more: the removed account owns no clip by then."""

    def __init__(self, videos: VideoRepository, unit_of_work: UnitOfWork) -> None:
        self.videos = videos
        self.unit_of_work = unit_of_work

    def execute(self, survivor_id: UUID, removed_id: UUID) -> int:
        moved = self.videos.reassign_owner(removed_id, survivor_id)
        self.unit_of_work.commit()
        logger.info("Clips reassigned survivor_id=%s removed_id=%s clips=%s", survivor_id, removed_id, moved)
        return moved
