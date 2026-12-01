"""How the interactions of two merged accounts become one (B-082, decision 40 and the answers of 2026-12-01)."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.modules.interactions.domain.views import VideoView


@dataclass(frozen=True)
class ReactionRow:
    """One emoji a user left on a clip, with its dates (the most recent are kept over the maximum)."""

    video_id: UUID
    reaction_type: str
    created_at: datetime
    updated_at: datetime


def _earliest(*dates: datetime | None) -> datetime | None:
    present = [date for date in dates if date is not None]
    return min(present) if present else None


def _latest(*dates: datetime | None) -> datetime | None:
    present = [date for date in dates if date is not None]
    return max(present) if present else None


def _recency(date: datetime | None) -> tuple:
    return (date is not None, date) if date is not None else (False,)


def merge_views(survivor: VideoView, removed: VideoView) -> VideoView:
    """One view of a clip from the two accounts' views of it, for the survivor.

    Why it exists:
        Decision 40 keeps one view with the first and the last date. The rest
        was answered on 2026-12-01: seen if either was, with the earliest
        «seen» date of those that are; the plays add up; the last origin and
        device come from the view seen most recently.
    """
    seen_dates = [view.seen_at for view in (survivor, removed) if view.seen]
    # The most recent play wins; without dates, the survivor's. (A missing date sorts first.)
    newest = removed if _recency(removed.last_seen_at) > _recency(survivor.last_seen_at) else survivor
    return VideoView(
        video_id=survivor.video_id,
        user_id=survivor.user_id,
        seen=bool(seen_dates),
        seen_at=_earliest(*seen_dates) if seen_dates else _earliest(survivor.seen_at, removed.seen_at),
        first_seen_at=_earliest(survivor.first_seen_at, removed.first_seen_at),
        last_seen_at=_latest(survivor.last_seen_at, removed.last_seen_at),
        view_count=survivor.view_count + removed.view_count,
        last_origin=newest.last_origin,
        last_device=newest.last_device,
    )


def merge_reactions(survivor: list[ReactionRow], removed: list[ReactionRow], maximum: int) -> list[ReactionRow]:
    """The reactions the survivor keeps on one clip: the union without repeating an emoji, at most ``maximum``.

    Why it exists:
        Decision 40: over the maximum per user and clip, the most recent stay.
        For an emoji both accounts left, the most recent of the two counts.
    """
    by_type: dict[str, ReactionRow] = {}
    for row in [*survivor, *removed]:
        kept = by_type.get(row.reaction_type)
        if kept is None or (row.updated_at, row.created_at) > (kept.updated_at, kept.created_at):
            by_type[row.reaction_type] = row
    newest_first = sorted(by_type.values(), key=lambda row: (row.updated_at, row.created_at), reverse=True)
    return newest_first[: max(maximum, 0)]
