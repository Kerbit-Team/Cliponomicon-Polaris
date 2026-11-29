from uuid import UUID

from app.modules.access.public import Action, CheckAccess
from app.modules.videos.application.access import clip_facts
from app.modules.videos.application.errors import VideoNotFoundError, VideoPermissionError
from app.modules.videos.domain.ports import VideoRepository
from app.modules.videos.domain.video import Video
from app.shared.domain.actor import Actor


class GetVideo:
    def __init__(self, video_repository: VideoRepository, check_access: CheckAccess) -> None:
        self.video_repository = video_repository
        self.check_access = check_access

    def execute(self, video_id: UUID, current_user: Actor | None, action: Action = Action.VIEW) -> Video:
        """The clip, if ``current_user`` may do ``action`` on it (the ACL, B-068).

        Raises:
            VideoNotFoundError: no such clip.
            VideoPermissionError: the ACL does not allow it.
        """
        video = self.video_repository.get_by_id(video_id)

        if video is None:
            raise VideoNotFoundError

        if not self.check_access.can(current_user, action, clip_facts(video)):
            raise VideoPermissionError

        return video
