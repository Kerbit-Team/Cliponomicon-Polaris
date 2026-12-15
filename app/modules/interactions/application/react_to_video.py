from collections.abc import Callable
from uuid import UUID

from app.shared.domain.actor import Actor
from app.modules.interactions.application.errors import ClipNotFoundError, ClipNotVisibleError, VideoReactionLimitError
from app.modules.interactions.domain.ports import InteractionRepository
from app.modules.interactions.domain.interaction import VideoReaction
from app.modules.access.public import Action, CheckAccess
from app.modules.videos.public import Clips
from app.shared.domain.unit_of_work import UnitOfWork


class ReactToVideo:
    def __init__(
        self,
        clips: Clips,
        interaction_repository: InteractionRepository,
        unit_of_work: UnitOfWork,
        max_reactions_per_user: Callable[[], int],
        check_access: CheckAccess,
    ) -> None:
        self.check_access = check_access
        self.clips = clips
        self.interaction_repository = interaction_repository
        self.unit_of_work = unit_of_work
        # Read on every call: the owner can change it from the backoffice at any time.
        self.max_reactions_per_user = max_reactions_per_user

    def get_counts(self, video_id: UUID, current_user: Actor | None) -> dict[str, int]:
        self._allowed(video_id, current_user, Action.VIEW)

        return self.interaction_repository.get_reaction_counts(video_id)

    def set(
        self,
        video_id: UUID,
        reaction_type: str,
        current_user: Actor,
    ) -> VideoReaction:
        self._allowed(video_id, current_user, Action.INTERACT)

        reaction_count = self.interaction_repository.count_user_reactions(
            video_id,
            current_user.id,
        )
        has_reaction = self.interaction_repository.has_user_reaction(
            video_id,
            current_user.id,
            reaction_type,
        )
        limit = self.max_reactions_per_user()
        if reaction_count >= limit and not has_reaction:
            raise VideoReactionLimitError(limit)

        # A reaction the user already has may be set again even at the limit.
        reaction = self.interaction_repository.set_reaction(
            video_id,
            current_user.id,
            reaction_type,
        )
        self.unit_of_work.commit()
        return reaction

    def remove(self, video_id: UUID, current_user: Actor) -> None:
        self._allowed(video_id, current_user, Action.INTERACT)

        self.interaction_repository.remove_reaction(video_id, current_user.id)
        self.unit_of_work.commit()

    def _allowed(self, video_id: UUID, current_user: Actor | None, action: Action) -> None:
        clip = self.clips.facts(video_id)
        if clip is None:
            raise ClipNotFoundError
        if not self.check_access.can(current_user, action, clip):
            raise ClipNotVisibleError
