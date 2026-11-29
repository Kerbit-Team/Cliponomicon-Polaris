"""The access rules of one clip, for its owner and the admins (B-068, phase C)."""

from uuid import UUID

from app.modules.access.public import AccessRule, ManageRules, RuleSpec, Scope
from app.modules.videos.application.access import clip_facts
from app.modules.videos.application.errors import VideoNotFoundError
from app.modules.videos.domain.ports import VideoRepository
from app.modules.videos.domain.video import Video
from app.shared.domain.actor import Actor


class ClipAccessRules:
    """List, add and remove the rules whose scope is a clip.

    Why it exists:
        ``access`` decides who may manage a rule but does not know clips; this
        loads the clip so ``ManageRules`` gets its owner. Permission, duplicate
        and unknown-user errors come from ``access`` unchanged.

    Raises:
        VideoNotFoundError: no such clip.
    """

    def __init__(self, video_repository: VideoRepository, manage_rules: ManageRules) -> None:
        self.video_repository = video_repository
        self.manage_rules = manage_rules

    def list(self, video_id: UUID, actor: Actor) -> list[AccessRule]:
        video = self._clip(video_id)
        return self.manage_rules.list(actor, Scope.clip(video.id), clip_facts(video))

    def add(self, video_id: UUID, spec: RuleSpec, actor: Actor) -> AccessRule:
        video = self._clip(video_id)
        return self.manage_rules.add(actor, spec.subject, spec.effect, spec.action, Scope.clip(video.id), clip_facts(video))

    def remove(self, video_id: UUID, rule_id: UUID, actor: Actor) -> None:
        video = self._clip(video_id)
        self.manage_rules.remove(actor, rule_id, clip_facts(video))

    def _clip(self, video_id: UUID) -> Video:
        video = self.video_repository.get_by_id(video_id)
        if video is None:
            raise VideoNotFoundError
        return video
