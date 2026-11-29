"""What notifications remembers of each notice (B-046, B-079): at most one per clip, or per carousel day."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class DeliveryKind(StrEnum):
    CLIP_READY = "clip_ready"
    CAROUSEL = "carousel"


class DeliveryStatus(StrEnum):
    SENT = "sent"
    FAILED = "failed"  # the channel kept failing until the last attempt
    SKIPPED = "skipped"  # nothing was sent, and ``reason`` says why


@dataclass(frozen=True)
class Delivery:
    """One notice: ``subject`` is the clip id, or the carousel's day (``YYYY-MM-DD``)."""

    kind: DeliveryKind
    subject: str
    status: DeliveryStatus
    reason: str | None
    created_at: datetime
