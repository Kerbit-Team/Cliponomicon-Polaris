"""Keep the clipper profiles (B-073) and answer for them."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.modules.clippers.domain.ports import (
    CategoryNames,
    ClipCards,
    ClipperProfileRepository,
    ClipperUsers,
    PublicClips,
    StarClipView,
)
from app.modules.clippers.domain.profiles import ClipperProfile, ClipperUser, PublicClip, group_by_owner, summarize
from app.shared.domain.actor import Actor
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)


class ClipperNotFoundError(Exception):
    """No visible profile for that user."""


class StarClipNotFoundError(Exception):
    pass


class StarClipNotAllowedError(Exception):
    """Not one of the user's own ready clips that anonymous visitors may see."""


def _recount(
    profile: ClipperProfile | None, user: ClipperUser, clips: list[PublicClip], existing_stars: set[UUID]
) -> ClipperProfile:
    summary = summarize(clips)
    profile = profile or ClipperProfile(user_id=user.user_id, username=user.username, display_name=user.display_name)
    profile.username, profile.display_name = user.username, user.display_name
    profile.clip_count, profile.star_category_id, profile.last_clip_at = (
        summary.clip_count, summary.star_category_id, summary.last_clip_at
    )
    if profile.star_clip_id is not None and profile.star_clip_id not in existing_stars:
        profile.star_clip_id = None  # deleted: it stays empty until the user picks another (decision 35)
    return profile


class RefreshClippers:
    """Recount one profile or all of them.

    Why it exists:
        The profile is a projection (decision 4): ``clippers`` keeps its own
        copy, rebuilt from what ``videos`` and the ACL say now, so a repeated
        order gives the same result. A clip that becomes public or hidden only
        through a rule is caught by ``rebuild``, which runs on a rule change of
        the instance, a category or a tag, and every night. A user that no
        longer exists loses its profile.
    """

    def __init__(
        self, profiles: ClipperProfileRepository, clips: PublicClips, users: ClipperUsers, unit_of_work: UnitOfWork
    ) -> None:
        self.profiles = profiles
        self.clips = clips
        self.users = users
        self.unit_of_work = unit_of_work

    def refresh(self, user_id: UUID | None = None, clip_id: UUID | None = None) -> ClipperProfile | None:
        if user_id is None and clip_id is not None:
            user_id = self.clips.owner_of(clip_id)
        if user_id is None:
            logger.info("Clipper refresh skipped reason=clip_not_found clip_id=%s", clip_id)
            return None
        profile = self.stage(user_id)
        self.unit_of_work.commit()
        return profile

    def rebuild(self) -> int:
        """Returns how many profiles are visible afterwards."""
        grouped = group_by_owner(self.clips.all())
        user_ids = set(grouped) | self.profiles.user_ids()
        users = self.users.users(user_ids)
        stored = {user_id: self.profiles.get(user_id) for user_id in user_ids}
        stars = {profile.star_clip_id for profile in stored.values() if profile is not None and profile.star_clip_id}
        existing = self.clips.existing(stars)
        visible = 0
        for user_id in user_ids:
            if user_id not in users:
                self.profiles.remove(user_id)
                continue
            profile = _recount(stored[user_id], users[user_id], grouped.get(user_id, []), existing)
            self.profiles.save(profile)
            visible += profile.visible
        self.unit_of_work.commit()
        logger.info("Clipper profiles rebuilt profiles=%s visible=%s", len(user_ids), visible)
        return visible

    def merge(self, survivor_id: UUID, removed_id: UUID) -> ClipperProfile | None:
        """Recount the survivor of an account merge and drop the removed account's profile (B-082).

        Why it exists:
            Decision 40: the star clip is the survivor's or, if it has none,
            the removed account's. By now ``videos`` gave that clip to the
            survivor; one deleted meanwhile is cleared by the recount.
            Repeating it changes nothing more.
        """
        removed = self.profiles.get(removed_id)
        stored = self.profiles.get(survivor_id)
        if removed is not None and removed.star_clip_id and (stored is None or stored.star_clip_id is None):
            profile = self.stage(survivor_id)  # creates it if the survivor had none
            if profile is not None:
                profile.star_clip_id = removed.star_clip_id
                self.profiles.save(profile)
        profile = self.stage(survivor_id)
        self.profiles.remove(removed_id)
        self.unit_of_work.commit()
        return profile

    def stage(self, user_id: UUID) -> ClipperProfile | None:
        """Recount one profile without committing; None if the user no longer exists."""
        user = self.users.users([user_id]).get(user_id)
        if user is None:
            self.profiles.remove(user_id)
            return None
        stored = self.profiles.get(user_id)
        stars = {stored.star_clip_id} if stored is not None and stored.star_clip_id else set()
        profile = _recount(stored, user, self.clips.of_owner(user_id), self.clips.existing(stars))
        self.profiles.save(profile)
        return profile


@dataclass(frozen=True)
class StarCategoryView:
    id: UUID
    name: str


@dataclass(frozen=True)
class ClipperView:
    user_id: UUID
    username: str
    display_name: str | None
    has_avatar: bool
    clip_count: int
    star_category: StarCategoryView | None
    star_clip: StarClipView | None
    last_clip_at: datetime | None


@dataclass(frozen=True)
class ClipperViewPage:
    items: list[ClipperView]
    total: int


class ClipperQueries:
    """The public listing and profile.

    Why it exists:
        Names, the avatar, the category name and the star clip are read live
        from their modules: the stored names only order and search. A star
        clip hidden by the ACL is not shown, but the choice is kept.
    """

    def __init__(
        self,
        profiles: ClipperProfileRepository,
        users: ClipperUsers,
        categories: CategoryNames,
        cards: ClipCards,
    ) -> None:
        self.profiles = profiles
        self.users = users
        self.categories = categories
        self.cards = cards

    def list(self, query: str | None, limit: int, offset: int) -> ClipperViewPage:
        page = self.profiles.list_visible(query.strip() if query and query.strip() else None, limit, offset)
        return ClipperViewPage(self._views(page.items), page.total)

    def get(self, user_id: UUID) -> ClipperView:
        profile = self.profiles.get(user_id)
        views = self._views([profile]) if profile is not None and profile.visible else []
        if not views:
            raise ClipperNotFoundError
        return views[0]

    def avatar(self, user_id: UUID) -> tuple[bytes, str]:
        profile = self.profiles.get(user_id)
        avatar = self.users.avatar(user_id) if profile is not None and profile.visible else None
        if avatar is None:
            raise ClipperNotFoundError
        return avatar

    def _views(self, profiles: list[ClipperProfile]) -> list[ClipperView]:
        users = self.users.users([profile.user_id for profile in profiles])
        names = self.categories.names({p.star_category_id for p in profiles if p.star_category_id})
        cards = self.cards.public_cards({p.star_clip_id for p in profiles if p.star_clip_id})
        views = []
        for profile in profiles:
            user = users.get(profile.user_id)
            if user is None:
                continue  # deleted since the last recount
            category = (
                StarCategoryView(profile.star_category_id, names[profile.star_category_id])
                if profile.star_category_id in names
                else None
            )
            views.append(
                ClipperView(
                    user_id=profile.user_id,
                    username=user.username,
                    display_name=user.display_name,
                    has_avatar=user.has_avatar,
                    clip_count=profile.clip_count,
                    star_category=category,
                    star_clip=cards.get(profile.star_clip_id) if profile.star_clip_id else None,
                    last_clip_at=profile.last_clip_at,
                )
            )
        return views


class StarClip:
    """The user's own choice of star clip (decision 35)."""

    def __init__(
        self, refresh: RefreshClippers, profiles: ClipperProfileRepository, clips: PublicClips, unit_of_work: UnitOfWork
    ) -> None:
        self.refresh = refresh
        self.profiles = profiles
        self.clips = clips
        self.unit_of_work = unit_of_work

    def choose(self, actor: Actor, clip_id: UUID) -> None:
        """Raises StarClipNotFoundError, or StarClipNotAllowedError for another's clip or one not public and ready."""
        owner = self.clips.owner_of(clip_id)
        if owner is None:
            raise StarClipNotFoundError
        if owner != actor.id or clip_id not in {clip.clip_id for clip in self.clips.of_owner(actor.id)}:
            raise StarClipNotAllowedError
        self._set(actor.id, clip_id)

    def clear(self, actor: Actor) -> None:
        self._set(actor.id, None)

    def _set(self, user_id: UUID, clip_id: UUID | None) -> None:
        # Recounted first, so a profile that did not exist yet is created with the right numbers.
        profile = self.refresh.stage(user_id)
        if profile is None:
            raise StarClipNotFoundError  # the user is gone
        profile.star_clip_id = clip_id
        self.profiles.save(profile)
        self.unit_of_work.commit()
