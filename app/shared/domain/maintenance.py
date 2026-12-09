"""Maintenance mode (B-080, decision 38c): while it is on, the API answers 503 and the workers take no work.

The mark lives outside the database, because a restore replaces the whole database.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class MaintenanceState:
    since: datetime
    reason: str


class MaintenanceUnavailableError(Exception):
    """The place where the mark lives did not answer."""


class MaintenanceSwitch(ABC):
    @abstractmethod
    def state(self) -> MaintenanceState | None:
        """The mark, or None when maintenance is off.

        Raises:
            MaintenanceUnavailableError: the mark cannot be read.
        """

    @abstractmethod
    def turn_on(self, state: MaintenanceState) -> None:
        """Raises MaintenanceUnavailableError when the mark cannot be written."""

    @abstractmethod
    def turn_off(self) -> None:
        """Raises MaintenanceUnavailableError when the mark cannot be removed; one already off is fine."""
