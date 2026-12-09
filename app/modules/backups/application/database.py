"""The database copy (B-080, decision 38b): a native dump of the engine, compressed, in the destination."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from app.modules.backups.domain.model import (
    BackupCopy,
    BackupKind,
    BackupStatus,
    NoDestinationError,
    copies_to_prune,
)
from app.modules.backups.domain.ports import (
    BackupCopyRepository,
    BackupStorage,
    BackupStorageError,
    DatabaseBackupError,
    DatabaseBackupTool,
    DestinationRepository,
)
from app.shared.domain.locks import DistributedLock
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)

LOCK_NAME = "backups.database"
INTERRUPTED = "Interrumpida: el worker se paró durante la copia"


@dataclass(frozen=True)
class DatabaseBackupPolicy:
    """What «Copias de seguridad» says, read again on every run."""

    instance_name: str
    maximum: int


class BackupFailedError(Exception):
    """The copy was recorded as failed; the flow step fails so it is retried and shows in «Flujos»."""


class BackupDatabase:
    """Runs ``backups.database.run``."""

    def __init__(
        self,
        destinations: DestinationRepository,
        copies: BackupCopyRepository,
        tool: DatabaseBackupTool,
        storage: BackupStorage,
        unit_of_work: UnitOfWork,
        lock: DistributedLock,
        policy: Callable[[], DatabaseBackupPolicy],
        now: Callable[[], datetime],
    ) -> None:
        self.destinations = destinations
        self.copies = copies
        self.tool = tool
        self.storage = storage
        self.unit_of_work = unit_of_work
        self.lock = lock
        self.policy = policy
        self.now = now

    def execute(self, prune: bool = True) -> BackupCopy | None:
        """Dump the database to its destination, record the copy and drop the copies past the maximum.

        Why it exists:
            The copy is recorded as ``running`` before the dump, so a crash
            leaves a trace. A failed dump leaves no half file: it is deleted
            and the copy is recorded as failed. Old copies go only after a new
            one is completed: their rows first, in the commit, and their files
            after it. Two runs at once are avoided with a lock: the second one
            does nothing and returns None. Holding the lock, a standalone copy
            still ``running`` is one whose worker died: it is marked failed and
            its half file removed. A file that already exists (two runs in the
            same second) is never overwritten, nor removed by the failure.
            ``prune=False`` keeps every old copy: the copy ``app restore``
            makes before loading another must not delete the one it restores.

        Raises:
            NoDestinationError: no destination is marked «Para la base».
            BackupFailedError: the dump or the destination failed (the copy is recorded).
        """
        handle = self.lock.acquire(LOCK_NAME)
        if handle is None:
            logger.info("A database backup is already running, this one is skipped")
            return None
        with handle:
            return self._run(prune)

    def _run(self, prune: bool) -> BackupCopy:
        self._close_interrupted()
        destination = self.destinations.for_kind(BackupKind.DATABASE)
        if destination is None:
            raise NoDestinationError(BackupKind.DATABASE)
        policy = self.policy()
        started = self.now()
        relative = f"{policy.instance_name}/database/{started:%Y%m%dT%H%M%SZ}.sql.gz"
        copy = BackupCopy(
            kind=BackupKind.DATABASE,
            destination_id=destination.id,
            destination_name=destination.name,
            path=f"{destination.folder.rstrip('/')}/{relative}",
            started_at=started,
        )
        self.copies.save(copy)
        self.unit_of_work.commit()

        target = None
        try:
            target = self.storage.prepare(destination.folder, relative)
            copy.path = str(target)
            self.tool.dump(target)
            copy.size_bytes, copy.checksum = self.storage.describe(target)
        except (DatabaseBackupError, BackupStorageError, OSError) as error:
            if target is not None:  # only the file this run started
                self.storage.remove(copy.path)
            copy.status, copy.error, copy.finished_at = BackupStatus.FAILED, str(error)[:500], self.now()
            self.copies.save(copy)
            self.unit_of_work.commit()
            logger.error("Database backup failed copy_id=%s error=%s", copy.id, copy.error)
            raise BackupFailedError(copy.error) from error

        copy.status, copy.finished_at = BackupStatus.COMPLETED, self.now()
        self.copies.save(copy)
        doomed = copies_to_prune(self.copies.of_kind(BackupKind.DATABASE), policy.maximum) if prune else []
        for old in doomed:
            self.copies.remove(old.id)
        self.unit_of_work.commit()
        for old in doomed:  # files cannot be rolled back: after the commit
            self.storage.remove(old.path)
        logger.info(
            "Database backup completed copy_id=%s size_bytes=%s pruned=%s", copy.id, copy.size_bytes, len(doomed)
        )
        return copy

    def _close_interrupted(self) -> None:
        interrupted = [
            copy
            for copy in self.copies.of_kind(BackupKind.DATABASE)
            if copy.status == BackupStatus.RUNNING and copy.paired_id is None
        ]
        for copy in interrupted:
            copy.status, copy.error, copy.finished_at = BackupStatus.FAILED, INTERRUPTED, self.now()
            self.copies.save(copy)
        if interrupted:
            self.unit_of_work.commit()
        for copy in interrupted:
            self.storage.remove(copy.path)
            logger.warning("Interrupted database backup closed copy_id=%s", copy.id)
