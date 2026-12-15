"""What backups needs from outside: its tables, the engine's dump program and the destination folders."""

from abc import ABC, abstractmethod
from pathlib import Path
from uuid import UUID

from app.modules.backups.domain.model import BackupCopy, BackupKind, Destination
from app.modules.backups.domain.videos import SourceFile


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
    """The database engine's own dump program, one adapter per engine (decision 38b)."""

    @abstractmethod
    def dump(self, target: Path) -> None:
        """Write a consistent, gzip-compressed dump to ``target``, without locking the tables.

        Raises:
            DatabaseBackupError: the program is missing or failed.
        """

    @abstractmethod
    def check(self, source: Path) -> None:
        """Raises DatabaseBackupError when ``source`` is not a dump of this engine, the only one ``load`` takes."""

    @abstractmethod
    def load(self, source: Path) -> None:
        """Replace the whole database with a gzip-compressed dump made by ``dump``.

        Every table goes first, also those the dump does not have (added by a later migration).

        Raises:
            DatabaseBackupError: the program is missing or failed; the database may be half loaded.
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

    @abstractmethod
    def prepare_folder(self, folder: str, relative_path: str) -> Path:
        """Create a new, empty folder under ``folder`` and return its absolute path.

        Raises:
            BackupStorageError: ``folder`` is missing, the path leaves it, or the new folder already exists.
        """

    @abstractmethod
    def list_files(self, root: str, folders: tuple[str, ...]) -> list[SourceFile]:
        """Every file under those folders of ``root``, with paths relative to ``root``, sorted."""

    @abstractmethod
    def copy_file(self, root: str, relative_path: str, target_folder: Path) -> str:
        """Copy ``root/relative_path`` to ``target_folder/relative_path``, keeping its modification time; returns its SHA-256."""

    @abstractmethod
    def write_text(self, path: Path, text: str) -> None: ...

    @abstractmethod
    def read_text(self, path: str) -> str:
        """Raises BackupStorageError when the file cannot be read."""

    @abstractmethod
    def remove_folder(self, path: str) -> None:
        """Delete a folder and all it holds by its absolute path; one already gone is fine. Then its parent, if left empty."""

    @abstractmethod
    def exists(self, path: str) -> bool:
        """Whether a file or folder is there, by its absolute path."""

    @abstractmethod
    def list_folders(self, path: str) -> list[str]:
        """The absolute paths of the folders right under ``path``, sorted; none if it is not a folder."""

    @abstractmethod
    def check_gzip(self, path: str) -> None:
        """Read a gzip file to the end.

        Raises:
            BackupStorageError: it cannot be read or it is not a whole gzip file.
        """
