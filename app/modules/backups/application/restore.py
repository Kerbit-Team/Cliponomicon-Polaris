"""Restoring a copy (B-080, decision 38c): check it before touching anything, then put the videos back.

``app restore`` (``app/bootstrap/restore_cli.py``) runs these steps between turning maintenance on and off.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath

from app.modules.backups.application.videos import is_copy_folder
from app.modules.backups.domain.model import BackupCopy, BackupKind, BackupStatus, Destination
from app.modules.backups.domain.ports import (
    BackupCopyRepository,
    BackupStorage,
    BackupStorageError,
    DatabaseBackupError,
    DatabaseBackupTool,
    DestinationRepository,
)
from app.modules.backups.domain.restore import (
    RestoreError,
    RestoreFile,
    RestorePlan,
    TargetChanges,
    chain_files,
    restore_chain,
    target_changes,
)
from app.modules.backups.domain.videos import DATABASE_NAME, FILES_FOLDER, MANIFEST_NAME, Manifest
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)

DUMP_SUFFIX = ".sql.gz"
Progress = Callable[[int, int], None]


def _quiet(_done: int, _total: int) -> None:
    pass


class PrepareRestore:
    """Reads a copy from its path and checks every checksum; nothing is changed.

    Why it exists:
        Decision 38c: a restore aborts before touching anything if the copy
        is not whole. The copy is read from the destination alone, so it
        works when the database is lost. A database copy has no manifest:
        its gzip is read to the end and, when the record still has it,
        its SHA-256 compared. A videos copy brings the full copy and the
        incrementals before it in its chain, and every file they restore is
        read and compared with its manifest. A dump only loads on the engine
        that made it, so another one is refused here too (B-096).

    Raises:
        RestoreError: the path is not a copy, a file is missing, a checksum does not match or the dump is of another engine.
    """

    def __init__(self, storage: BackupStorage, folders: tuple[str, ...], tool: DatabaseBackupTool) -> None:
        self.storage = storage
        self.tool = tool
        self.folders = folders  # the videos storage folders a copy may write to

    def execute(self, path: str, recorded_checksum: str | None = None, progress: Progress = _quiet) -> RestorePlan:
        path = str(PurePosixPath(path))  # «a//b/» → «a/b»: it is compared with the folders of its chain
        if not self.storage.exists(path):
            raise RestoreError(f"No existe {path} en este contenedor: ¿está montado el destino en el worker?")
        if path.endswith(DUMP_SUFFIX):
            return self._database(path, recorded_checksum, progress)
        return self._videos(path, progress)

    def _database(self, path: str, recorded: str | None, progress: Progress) -> RestorePlan:
        parts = PurePosixPath(path)
        if parts.name == DATABASE_NAME and is_copy_folder(str(parts.parent)):
            raise RestoreError(f"Es el volcado de una copia de vídeos: restaura la copia entera ({parts.parent})")
        if parts.parent.name != "database" or ".." in parts.parts:
            raise RestoreError(f"{path} no es una copia de la base: debe estar en <destino>/<instancia>/database/")
        progress(0, 1)
        try:
            self.storage.check_gzip(path)
            _size, checksum = self.storage.describe(Path(path))
        except (BackupStorageError, OSError) as error:
            raise RestoreError(str(error)) from error
        if recorded and recorded != checksum:
            raise RestoreError(f"El checksum de {path} no coincide con el del registro de copias")
        self._require_this_engine(path)
        progress(1, 1)
        return RestorePlan(
            kind=BackupKind.DATABASE,
            path=path,
            instance=parts.parent.parent.name,
            created_at=parts.name[: -len(DUMP_SUFFIX)],
            database=path,
            database_sha256=checksum,
        )

    def _videos(self, path: str, progress: Progress) -> RestorePlan:
        if not is_copy_folder(path) or not self.storage.exists(f"{path}/{MANIFEST_NAME}"):
            raise RestoreError(
                f"{path} no es una copia: debe ser un fichero .sql.gz o una carpeta de copia de vídeos con su "
                f"{MANIFEST_NAME}"
            )
        chain = restore_chain(path, self._chain_copies(path))
        manifest = chain[-1][1]
        if manifest.database is None:
            raise RestoreError(f"La copia {path} no tiene volcado de la base")
        files = list(chain_files(chain, FILES_FOLDER).values())
        for entry in files:
            self._require_safe(entry)
        database = f"{path}/{DATABASE_NAME}"
        total = len(files) + 1
        progress(0, total)
        self._require_same(database, manifest.database.size, manifest.database.sha256)
        self._require_this_engine(database)
        progress(1, total)
        for done, entry in enumerate(files, start=2):
            self._require_same(f"{entry.source_root}/{entry.path}", entry.size, entry.sha256)
            progress(done, total)
        return RestorePlan(
            kind=BackupKind.VIDEOS,
            path=path,
            instance=manifest.instance,
            created_at=manifest.created_at,
            database=database,
            database_sha256=manifest.database.sha256,
            chain=[folder for folder, _ in chain],
            files=files,
        )

    def _chain_copies(self, selected: str) -> list[tuple[str, Manifest]]:
        """The copies of the chain folder up to ``selected``; a later copy, or one without manifest, does not matter."""
        copies = []
        for folder in self.storage.list_folders(str(PurePosixPath(selected).parent)):
            if folder > selected:
                continue
            manifest_path = f"{folder}/{MANIFEST_NAME}"
            if not self.storage.exists(manifest_path):
                continue  # a copy that failed before writing it
            try:
                copies.append((folder, Manifest.from_json(self.storage.read_text(manifest_path))))
            except (BackupStorageError, ValueError) as error:
                raise RestoreError(f"No se puede leer {manifest_path}: {error}") from error
        return copies

    def _require_this_engine(self, database: str) -> None:
        try:
            self.tool.check(Path(database))
        except DatabaseBackupError as error:
            raise RestoreError(str(error)) from error

    def _require_safe(self, entry: RestoreFile) -> None:
        parts = PurePosixPath(entry.path).parts
        if not parts or PurePosixPath(entry.path).is_absolute() or ".." in parts or parts[0] not in self.folders:
            raise RestoreError(f"El manifest nombra un fichero fuera del almacenamiento de vídeos: {entry.path}")

    def _require_same(self, path: str, size: int, checksum: str) -> None:
        try:
            found_size, found = self.storage.describe(Path(path))
        except OSError as error:
            raise RestoreError(f"Falta {path} o no se puede leer: {error.strerror or error}") from error
        if (found_size, found) != (size, checksum):
            raise RestoreError(f"El checksum de {path} no coincide con el del manifest")


class RestoreVideos:
    """Makes the videos storage hold exactly the copy's files (full copy plus incrementals, in order).

    Why it exists:
        A file with the same size and modification time is left alone, so
        restoring over a storage that changed little copies little. Files the
        copy does not have are deleted. Each copied file is checked again
        against its manifest.

    Raises:
        RestoreError: a copied file does not match; the storage is half restored.
    """

    def __init__(self, storage: BackupStorage) -> None:
        self.storage = storage

    def execute(self, plan: RestorePlan, root: str, folders: tuple[str, ...], progress: Progress = _quiet) -> TargetChanges:
        changes = target_changes(self.storage.list_files(root, folders), plan.files)
        total = len(changes.to_delete) + len(changes.to_copy)
        done = 0
        for relative in changes.to_delete:
            self.storage.remove(f"{root.rstrip('/')}/{relative}")
            done += 1
            progress(done, total)
        for entry in changes.to_copy:
            checksum = self.storage.copy_file(entry.source_root, entry.path, Path(root))
            if checksum != entry.sha256:
                raise RestoreError(f"El fichero {entry.path} cambió al copiarlo: el checksum no coincide")
            done += 1
            progress(done, total)
        logger.info(
            "Videos restored copied=%s deleted=%s unchanged=%s",
            len(changes.to_copy),
            len(changes.to_delete),
            changes.unchanged,
        )
        return changes


@dataclass(frozen=True)
class BackupRecord:
    destinations: list[Destination]
    copies: list[BackupCopy]


class KeepBackupRecord:
    """Puts back, after loading a dump, the destinations and copies the instance had before (answer of 2026-12-08).

    Why it exists:
        A restore does not change what the destinations hold, but the dump
        brings the record of when it was made: its own copy as ``running``
        (the row is saved before the dump), which the next copy would close
        as interrupted and delete, and none of the later copies. With no
        record read before (a lost database), the copy's record stays and
        only the restored copy and its dump are closed as completed.
    """

    def __init__(
        self, destinations: DestinationRepository, copies: BackupCopyRepository, unit_of_work: UnitOfWork
    ) -> None:
        self.destinations = destinations
        self.copies = copies
        self.unit_of_work = unit_of_work

    def read(self) -> BackupRecord:
        return BackupRecord(
            destinations=self.destinations.list(),
            copies=self.copies.of_kind(BackupKind.DATABASE) + self.copies.of_kind(BackupKind.VIDEOS),
        )

    def put_back(self, record: BackupRecord | None, plan: RestorePlan, now: datetime) -> None:
        if record is None:
            self._close_restored(plan, now)
        else:
            self._replace(record)
        self.unit_of_work.commit()

    def _replace(self, record: BackupRecord) -> None:
        # Removed first: a loaded destination may have the name of a kept one under another id.
        kept_copies = {copy.id for copy in record.copies}
        for copy in self.copies.of_kind(BackupKind.DATABASE) + self.copies.of_kind(BackupKind.VIDEOS):
            if copy.id not in kept_copies:
                self.copies.remove(copy.id)
        kept_destinations = {destination.id for destination in record.destinations}
        for destination in self.destinations.list():
            if destination.id not in kept_destinations:
                self.destinations.remove(destination.id)
        for destination in record.destinations:
            self.destinations.save(destination)
        for copy in record.copies:
            self.copies.save(copy)

    def _close_restored(self, plan: RestorePlan, now: datetime) -> None:
        for copy in self.copies.of_kind(BackupKind.DATABASE) + self.copies.of_kind(BackupKind.VIDEOS):
            if copy.status == BackupStatus.RUNNING and copy.path in (plan.path, plan.database):
                copy.status, copy.error, copy.finished_at = BackupStatus.COMPLETED, None, now
                if copy.path == plan.database and copy.checksum is None:
                    copy.checksum = plan.database_sha256
                self.copies.save(copy)
