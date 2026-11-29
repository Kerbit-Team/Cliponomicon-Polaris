"""A clipper's profile (B-073, decision 35): a projection of their public, ready clips."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True)
class PublicClip:
    """A ready clip an anonymous visitor may see: what the profile is counted from."""

    clip_id: UUID
    owner_id: UUID
    created_at: datetime
    category_ids: frozenset[UUID] = field(default_factory=frozenset)


@dataclass(frozen=True)
class ClipperUser:
    """The names of a user, read from accounts."""

    user_id: UUID
    username: str
    display_name: str | None
    has_avatar: bool = False


@dataclass
class ClipperProfile:
    """The stored profile. Hidden (not listed) while ``clip_count`` is 0, kept so the star clip choice survives."""

    user_id: UUID
    username: str
    display_name: str | None
    clip_count: int = 0
    star_category_id: UUID | None = None
    star_clip_id: UUID | None = None
    last_clip_at: datetime | None = None

    @property
    def visible(self) -> bool:
        return self.clip_count > 0


@dataclass(frozen=True)
class ClipSummary:
    """What a recount gives for one owner."""

    clip_count: int
    star_category_id: UUID | None
    last_clip_at: datetime | None


def summarize(clips: Iterable[PublicClip]) -> ClipSummary:
    """Count the clips and pick the star category.

    Why it exists:
        Decision 35: the star category is the one with most clips; on a tie,
        the one of the owner's most recent clip wins. If that clip has several
        of the tied categories (or none of them), the tied category whose own
        newest clip is the most recent wins, and the smallest id after that,
        so the answer never depends on the order the clips came in.
    """
    clips = list(clips)
    if not clips:
        return ClipSummary(0, None, None)
    counts: dict[UUID, int] = defaultdict(int)
    newest: dict[UUID, datetime] = {}
    for clip in clips:
        for category_id in clip.category_ids:
            counts[category_id] += 1
            if category_id not in newest or clip.created_at > newest[category_id]:
                newest[category_id] = clip.created_at
    star = None
    if counts:
        star = min(counts, key=lambda category_id: (-counts[category_id], -newest[category_id].timestamp(), str(category_id)))
    return ClipSummary(len(clips), star, max(clip.created_at for clip in clips))


def group_by_owner(clips: Iterable[PublicClip]) -> dict[UUID, list[PublicClip]]:
    grouped: dict[UUID, list[PublicClip]] = defaultdict(list)
    for clip in clips:
        grouped[clip.owner_id].append(clip)
    return dict(grouped)
