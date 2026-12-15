from uuid import UUID

from app.modules.access.public import Action, CheckAccess
from app.modules.interactions.application.errors import ClipNotFoundError, ClipNotVisibleError
from app.modules.interactions.domain.ports import InteractionRepository
from app.modules.videos.public import Clips
from app.shared.domain.actor import Actor
from app.shared.domain.unit_of_work import UnitOfWork


class FavoriteVideo:
    """Mark a clip as favorite, or stop.

    Why it exists:
        The favorite and the clip's count are saved together. The clip is locked
        first, so two people marking it at once wait for each other instead of
        blocking, and the count only moves if the favorite really changed.

    Raises:
        ClipNotFoundError: no such clip.
        ClipNotVisibleError: the ACL, or the link, does not let the actor interact with it.
    """

    def __init__(
        self,
        clips: Clips,
        interaction_repository: InteractionRepository,
        unit_of_work: UnitOfWork,
        check_access: CheckAccess,
    ) -> None:
        self.clips = clips
        self.interaction_repository = interaction_repository
        self.unit_of_work = unit_of_work
        self.check_access = check_access

    def add(self, video_id: UUID, current_user: Actor) -> None:
        self._lock_allowed(video_id, current_user)
        if self.interaction_repository.add_favorite(video_id, current_user.id):
            self.clips.change_favorite_counts([video_id], 1)
        self.unit_of_work.commit()

    def remove(self, video_id: UUID, current_user: Actor) -> None:
        self._lock_allowed(video_id, current_user)
        if self.interaction_repository.remove_favorite(video_id, current_user.id):
            self.clips.change_favorite_counts([video_id], -1)
        self.unit_of_work.commit()

    def _lock_allowed(self, video_id: UUID, current_user: Actor) -> None:
        clip = self.clips.facts(video_id)
        if clip is None:
            raise ClipNotFoundError
        if not self.check_access.can(current_user, Action.INTERACT, clip):
            raise ClipNotVisibleError
        self.clips.lock([video_id])
