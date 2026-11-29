"""What discovery needs: where the day's selection is kept, and the public clips of videos."""

from abc import ABC, abstractmethod
from collections.abc import Iterable
from datetime import date
from uuid import UUID


class CarouselStoreUnavailable(Exception):
    """The store (Redis) did not answer: the caller falls back to the seeded choice (decision 26)."""


class CarouselStore(ABC):
    @abstractmethod
    def get(self, day: date) -> list[UUID] | None:
        """The selection of ``day``, or None if there is none. Raises CarouselStoreUnavailable."""

    @abstractmethod
    def keep(self, day: date, clip_ids: list[UUID]) -> list[UUID]:
        """Keep ``clip_ids`` unless ``day`` already has a selection; returns the one that stays.

        Raises CarouselStoreUnavailable.
        """


class PublicClipIds(ABC):
    @abstractmethod
    def all(self) -> list[UUID]:
        """Every ready clip an anonymous visitor may see now."""

    @abstractmethod
    def still_public(self, clip_ids: Iterable[UUID]) -> set[UUID]:
        """Which of these are still ready, not deleted and visible to an anonymous visitor."""
