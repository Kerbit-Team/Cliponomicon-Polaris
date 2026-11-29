"""Choose and read the daily carousel (B-078, decision 37)."""

import random
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from app.modules.discovery.domain.carousel import choose, seeded_for
from app.modules.discovery.domain.events import CarouselSelected
from app.modules.discovery.domain.ports import CarouselStore, CarouselStoreUnavailable, PublicClipIds
from app.shared.domain.messaging import Outbox
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class Carousel:
    day: date
    clip_ids: list[UUID]


class DailyCarousel:
    """Why it exists:
        Decision 37: a selection at random each local day, kept in Redis. A
        lost key is chosen again (it may change mid-day); the first selection
        stored wins, so the task and a request at the same time agree. Without
        Redis the choice is seeded by the date, the same all day (plan answer).
        Reading drops the clips that are no longer public or were deleted,
        without choosing again until the next day.
    """

    def __init__(
        self,
        store: CarouselStore,
        clips: PublicClipIds,
        today: Callable[[], date],
        generator: Callable[[], random.Random] = random.SystemRandom,
    ) -> None:
        self.store = store
        self.clips = clips
        self.today = today
        self.generator = generator

    def read(self) -> Carousel:
        day = self.today()
        selection = self._selection(day, use_stored=True)
        public = self.clips.still_public(selection)
        return Carousel(day, [clip_id for clip_id in selection if clip_id in public])

    def select(self, outbox: Outbox, unit_of_work: UnitOfWork) -> Carousel:
        """The daily task: choose, keep and announce ``discovery.carousel.selected``."""
        day = self.today()
        selection = self._selection(day, use_stored=False)
        outbox.add(CarouselSelected(day=day, clip_ids=selection))
        unit_of_work.commit()
        logger.info("Daily carousel selected day=%s clips=%s", day, len(selection))
        return Carousel(day, selection)

    def _selection(self, day: date, *, use_stored: bool) -> list[UUID]:
        try:
            stored = self.store.get(day) if use_stored else None
            if stored is not None:
                return stored
            return self.store.keep(day, choose(self.clips.all(), self.generator()))
        except CarouselStoreUnavailable as error:
            logger.warning("Carousel store unavailable, using the choice seeded by the date day=%s error=%s", day, error)
            return choose(self.clips.all(), seeded_for(day))
