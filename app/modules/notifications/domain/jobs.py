"""Orders notifications runs (catalogue in `docs/notes/events.md` › Órdenes y trabajos)."""

from datetime import date
from uuid import UUID

from app.shared.domain.events import JobOrder


class NotifyClipReady(JobOrder):
    """Announce a clip that just became ready, once, if it is public and may be embedded (B-079, B-046).

    Before B-102 it was ``media.discord.notify``, run by media.
    """

    job_type = "notifications.discord.clip_ready"
    module = "notifications"

    clip_id: UUID
    last_attempt: bool = True


class NotifyCarousel(JobOrder):
    """Post the day's carousel to its webhook, once per day (B-078, B-079)."""

    job_type = "notifications.discord.carousel"
    module = "notifications"

    day: date
    clip_ids: list[UUID]
    last_attempt: bool = True
