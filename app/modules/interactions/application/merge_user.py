"""Moving a merged-away account's interactions to the account that stays (B-082, decision 40)."""

from dataclasses import dataclass, replace
from uuid import UUID

from app.modules.interactions.domain.merge import merge_reactions, merge_views
from app.modules.interactions.domain.ports import InteractionMergeStore
from app.modules.videos.public import Clips
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class MergedInteractions:
    favorites: int
    views: int
    reaction_clips: int
    comments: int


class MergeInteractionsOfUser:
    """Runs ``interactions.user.merge``."""

    def __init__(self, store: InteractionMergeStore, clips: Clips, unit_of_work: UnitOfWork) -> None:
        self.store = store
        self.clips = clips
        self.unit_of_work = unit_of_work

    def execute(self, survivor_id: UUID, removed_id: UUID, max_reactions: int) -> MergedInteractions:
        """Move everything of ``removed_id`` to ``survivor_id``, without repeats, in one transaction.

        Why it exists:
            A favourite of the same clip in both keeps the earliest date, a
            view is merged by ``merge_views`` and reactions by
            ``merge_reactions`` with «Reacciones por usuario» as the maximum.
            The removed account's rows go first, then the survivor's are
            rewritten for the clips the removed account touched. Repeating it
            changes nothing more: the removed account has no rows left.
        """
        favorites = self.store.favorites(removed_id)
        views = self.store.views(removed_id)
        reactions = self.store.reactions(removed_id)
        own_favorites = self.store.favorites(survivor_id)
        own_views = self.store.views(survivor_id)
        own_reactions = self.store.reactions(survivor_id)

        self.clips.lock(favorites)
        self.store.drop_user_rows(removed_id)
        passed_on = set()  # the clips whose count stays: the favorite only changes hands
        for video_id, created_at in favorites.items():
            mine = own_favorites.get(video_id)
            if self.store.put_favorite(survivor_id, video_id, min(created_at, mine) if mine else created_at):
                passed_on.add(video_id)
        self.clips.change_favorite_counts(favorites.keys() - passed_on, -1)
        for video_id, view in views.items():
            mine = own_views.get(video_id)
            ours = replace(view, user_id=survivor_id)
            self.store.put_view(merge_views(mine, ours) if mine else ours)
        for video_id, rows in reactions.items():
            self.store.put_reactions(
                survivor_id, video_id, merge_reactions(own_reactions.get(video_id, []), rows, max_reactions)
            )
        comments = self.store.reassign_comments(removed_id, survivor_id)
        self.unit_of_work.commit()

        result = MergedInteractions(len(favorites), len(views), len(reactions), comments)
        logger.info(
            "Interactions merged survivor_id=%s removed_id=%s favorites=%s views=%s reaction_clips=%s comments=%s",
            survivor_id, removed_id, result.favorites, result.views, result.reaction_clips, result.comments,
        )
        return result
