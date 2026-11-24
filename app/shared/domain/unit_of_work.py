from abc import ABC, abstractmethod


class UnitOfWork(ABC):
    """Transaction boundary for one use case.

    Why it exists: repositories only prepare changes; whoever orchestrates the
    operation (a use case, or a route without one) decides when everything is
    saved together. If something fails before ``commit``, nothing is saved.
    """

    @abstractmethod
    def commit(self) -> None:
        raise NotImplementedError

    @abstractmethod
    def rollback(self) -> None:
        raise NotImplementedError
