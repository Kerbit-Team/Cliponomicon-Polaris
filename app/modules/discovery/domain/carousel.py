"""The daily carousel (B-078, decision 37): up to 5 public clips chosen at random each local day."""

import random
from datetime import date
from uuid import UUID

CAROUSEL_SIZE = 5


def choose(candidates: list[UUID], generator: random.Random) -> list[UUID]:
    """Up to ``CAROUSEL_SIZE`` clips, without repeats; fewer if there are fewer (decision 37)."""
    return generator.sample(sorted(set(candidates), key=str), min(CAROUSEL_SIZE, len(set(candidates))))


def seeded_for(day: date) -> random.Random:
    """The fallback when the selection cannot be stored: the same day always gives the same clips (plan answer)."""
    return random.Random(f"cliponomicon-carousel-{day.isoformat()}")
