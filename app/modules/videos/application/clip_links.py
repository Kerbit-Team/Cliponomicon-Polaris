"""The temporary links of one clip, for its owner and the admins (B-069)."""

from uuid import UUID

from app.modules.access.public import ManageLinks, NewLink, TemporaryLink
from app.modules.videos.application.access import clip_facts
from app.modules.videos.application.errors import VideoNotFoundError
from app.modules.videos.domain.ports import VideoRepository
from app.modules.videos.domain.video import Video
from app.shared.domain.actor import Actor


class ClipLinks:
    """Create, list and revoke the links of a clip.

    Why it exists:
        ``access`` decides who may handle a link but does not know clips; this
        loads the clip so ``ManageLinks`` gets its owner, as ``ClipAccessRules``
        does for the rules. Other errors come from ``access`` unchanged.

    Raises:
        VideoNotFoundError: no such clip.
    """

    def __init__(self, video_repository: VideoRepository, manage_links: ManageLinks) -> None:
        self.video_repository = video_repository
        self.manage_links = manage_links

    def create(self, video_id: UUID, new: NewLink, actor: Actor) -> TemporaryLink:
        return self.manage_links.create(actor, clip_facts(self._clip(video_id)), new)

    def list(self, video_id: UUID, actor: Actor) -> list[TemporaryLink]:
        return self.manage_links.of_clip(actor, clip_facts(self._clip(video_id)))

    def revoke(self, video_id: UUID, link_id: UUID, actor: Actor) -> None:
        self.manage_links.revoke(actor, clip_facts(self._clip(video_id)), link_id)

    def _clip(self, video_id: UUID) -> Video:
        video = self.video_repository.get_by_id(video_id)
        if video is None:
            raise VideoNotFoundError
        return video
