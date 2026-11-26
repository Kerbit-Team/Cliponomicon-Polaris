from abc import ABC, abstractmethod


class UnitOfWork(ABC):
    """Transaction boundary for one use case.

    Why it exists: repositories only prepare changes; whoever orchestrates the
    operation (a use case, or a route without one) decides when everything is
    saved together. If something fails before ``commit``, nothing is saved.
    Since step 1.5a it also saves the events of the entities passed to
    ``track``, in the same transaction (decision 12).
    """

    @abstractmethod
    def track(self, *entities: object) -> None:
        """Entities this use case changed; their recorded events are saved on ``commit``."""

    @abstractmethod
    def commit(self) -> None:
        raise NotImplementedError

    @abstractmethod
    def rollback(self) -> None:
        raise NotImplementedError
