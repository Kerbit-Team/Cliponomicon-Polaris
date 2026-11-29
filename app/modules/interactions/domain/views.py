"""Seen and not seen (B-070, decision 33): one row per user and clip."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

MAX_DEVICE_LENGTH = 50


class ViewOrigin(StrEnum):
    """Where a view started (plan answer): a fixed list, so it can be grouped later."""

    CAROUSEL = "carousel"
    DIRECT = "direct"
    SEARCH = "search"
    EXTERNAL = "external"  # Discord or another site
    LINK = "link"  # a temporary link
    OTHER = "other"


@dataclass(frozen=True)
class VideoView:
    """What a user has seen of a clip.

    ``seen`` can be unmarked by hand while the dates and the count stay
    (plan answer). ``first_seen_at`` is empty for a clip only marked by hand.
    """

    video_id: UUID
    user_id: UUID
    seen: bool
    seen_at: datetime | None  # when it last became seen, by a view or by hand
    first_seen_at: datetime | None
    last_seen_at: datetime | None
    view_count: int
    last_origin: ViewOrigin | None
    last_device: str | None
