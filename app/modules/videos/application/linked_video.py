"""A clip opened through a temporary link (B-069, decision 28b)."""

from app.modules.access.public import Action, LinkGrant, LinkUnavailableError
from app.modules.videos.application.errors import VideoNotFoundError, VideoPermissionError
from app.modules.videos.application.get_video import GetVideo
from app.modules.videos.domain.ports import VideoRepository
from app.modules.videos.domain.video import Video
from app.shared.domain.actor import Actor


class GetLinkedVideo:
    """The clip of a link, if the link lets ``actor`` do ``action`` on it.

    Why it exists:
        ``GetVideo`` with the link's grant instead of the ACL. Its two errors
        (no clip, not allowed) become one, so a failed link never says whether
        the clip exists (decision 28b).

    Raises:
        LinkUnavailableError: whatever the reason.
    """

    def __init__(self, video_repository: VideoRepository, grant: LinkGrant) -> None:
        self.grant = grant
        self.get_video = GetVideo(video_repository, grant)

    def execute(self, actor: Actor | None, action: Action = Action.VIEW) -> Video:
        if self.grant.clip_id is None:
            raise LinkUnavailableError
        try:
            return self.get_video.execute(self.grant.clip_id, actor, action)
        except (VideoNotFoundError, VideoPermissionError):
            raise LinkUnavailableError from None
