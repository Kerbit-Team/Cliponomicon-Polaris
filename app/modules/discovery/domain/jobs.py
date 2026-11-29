"""Orders discovery runs (catalogue in `docs/notes/events.md` › Órdenes y trabajos)."""

from app.shared.domain.events import JobOrder


class SelectDailyCarousel(JobOrder):
    """Choose today's carousel, keep it and announce it (B-078); the daily task sends it at local midnight."""

    job_type = "discovery.carousel.select"
    module = "discovery"
