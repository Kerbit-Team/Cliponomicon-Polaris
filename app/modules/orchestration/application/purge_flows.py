from collections.abc import Callable
from datetime import datetime, timedelta

from app.modules.orchestration.domain.ports import FlowRepository
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)


class PurgeOldFlows:
    """Runs ``orchestration.flows.purge``: forget old flows (decision 19). 0 days keeps them forever."""

    def __init__(
        self,
        repository: FlowRepository,
        unit_of_work: UnitOfWork,
        now: Callable[[], datetime],
        finished_retention_days: int,
        dead_retention_days: int,
    ) -> None:
        self.repository = repository
        self.unit_of_work = unit_of_work
        self.now = now
        self.finished_retention_days = finished_retention_days
        self.dead_retention_days = dead_retention_days

    def execute(self) -> tuple[int, int]:
        now = self.now()
        finished, dead = self.repository.purge(
            finished_before=now - timedelta(days=self.finished_retention_days) if self.finished_retention_days else None,
            dead_before=now - timedelta(days=self.dead_retention_days) if self.dead_retention_days else None,
        )
        self.unit_of_work.commit()
        logger.info("Purged old flows finished=%s dead=%s", finished, dead)
        return finished, dead
