"""What backups needs from outside: its tables, the engine's dump program and the destination folders."""

from abc import ABC, abstractmethod
from pathlib import Path
from uuid import UUID

from app.modules.backups.domain.model import BackupCopy, BackupKind, Destination


class DestinationRepository(ABC):
    @abstractmethod
    def list(self) -> list[Destination]: ...

    @abstractmethod
    def get(self, destination_id: UUID) -> Destination | None: ...

    @abstractmethod
    def get_by_name(self, name: str) -> Destination | None: ...

    @abstractmethod
    def for_kind(self, kind: BackupKind) -> Destination | None:
        """The destination copies of ``kind`` go to now, or None."""

    @abstractmethod
    def save(self, destination: Destination) -> None: ...

    @abstractmethod
    def remove(self, destination_id: UUID) -> None: ...


class BackupCopyRepository(ABC):
    @abstractmethod
    def of_kind(self, kind: BackupKind) -> list[BackupCopy]: ...

    @abstractmethod
    def save(self, copy: BackupCopy) -> None: ...

    @abstractmethod
    def remove(self, copy_id: UUID) -> None: ...


class DatabaseBackupError(Exception):
    """The dump program failed; the message says why, without credentials."""


class DatabaseBackupTool(ABC):
    """The database engine's own dump program, one adapter per engine (decision 38b, B-096)."""

    @abstractmethod
    def dump(self, target: Path) -> None:
        """Write a consistent, gzip-compressed dump to ``target``, without locking the tables.

        Raises:
            DatabaseBackupError: the program is missing or failed.
        """


class BackupStorageError(Exception):
    """A destination folder cannot be used; the message says why."""


class BackupStorage(ABC):
    """The destination folders, as the worker sees them."""

    @abstractmethod
    def check_writable(self, folder: str) -> None:
        """Raises BackupStorageError when ``folder`` is missing or cannot be written."""

    @abstractmethod
    def prepare(self, folder: str, relative_path: str) -> Path:
        """The absolute path for a new file under ``folder``, with its parent folders created."""

    @abstractmethod
    def describe(self, path: Path) -> tuple[int, str]:
        """Size in bytes and SHA-256 of a written file."""

    @abstractmethod
    def remove(self, path: str) -> None:
        """Delete a file by its absolute path; one already gone is fine."""
