from uuid import UUID

from app.shared.domain.actor import Actor
from app.modules.videos.application.errors import VideoNotFoundError, VideoPermissionError
from app.modules.videos.domain.ports import VideoRepository
from app.modules.media.domain.ports import VideoStorage
from app.modules.videos.domain.video import can_delete_video
from app.shared.domain.actor import Role
from app.shared.domain.audit import AuditEntry, AuditLog
from app.shared.infrastructure.logging import get_logger
from app.shared.domain.unit_of_work import UnitOfWork


logger = get_logger(__name__)


class DeleteVideo:
    def __init__(
        self,
        video_repository: VideoRepository,
        video_storage: VideoStorage,
        unit_of_work: UnitOfWork,
        audit_log: AuditLog | None = None,
    ) -> None:
        self.video_repository = video_repository
        self.video_storage = video_storage
        self.unit_of_work = unit_of_work
        self.audit_log = audit_log

    def execute(self, video_id: UUID, current_user: Actor) -> None:
        """Delete a clip and, after the commit, its files.

        Why it exists:
            The owner or a super admin may delete. When someone other than the
            owner does it, it is an admin action and is audited (step 1.3c-2).

        Raises:
            VideoNotFoundError, VideoPermissionError.
        """
        video = self.video_repository.get_by_id(video_id)

        if video is None:
            raise VideoNotFoundError

        if not can_delete_video(video, current_user):
            raise VideoPermissionError

        self.video_repository.delete(video_id)
        video.announce_deleted()
        self.unit_of_work.track(video)
        if self.audit_log is not None and current_user.id != video.owner_id and current_user.role == Role.SUPER_ADMIN:
            self.audit_log.record(
                AuditEntry(
                    actor_id=current_user.id,
                    actor_name=current_user.display_name,
                    action="video.delete",
                    entity_type="video",
                    entity_id=str(video_id),
                    metadata={"title": video.title, "owner_id": str(video.owner_id)},
                )
            )
        self.unit_of_work.commit()
        try:
            self.video_storage.delete_video_files(video_id)
        except Exception:
            logger.exception("Failed to delete video files video_id=%s", video_id)
