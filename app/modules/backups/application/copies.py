"""The list of copies and deleting them by hand (B-080 phase C): only a super admin, audited."""

from __future__ import annotations  # ManageCopies.list would shadow the builtin in its annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import PurePosixPath
from uuid import UUID

from app.modules.backups.application import database, videos
from app.modules.backups.application.destinations import _require_super_admin
from app.modules.backups.domain.deletion import is_listed, plan_deletion
from app.modules.backups.domain.events import CopiesDeletionRequested
from app.modules.backups.domain.model import BackupBusyError, BackupCopy, BackupKind, BackupStatus
from app.modules.backups.domain.ports import BackupCopyRepository, BackupStorage, BackupStorageError
from app.shared.domain.actor import Actor
from app.shared.domain.audit import AuditEntry, AuditLog
from app.shared.domain.locks import DistributedLock
from app.shared.domain.messaging import Outbox
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class CopyView:
    """A row of the list: a copy and, for a videos copy, the database dump it made first."""

    copy: BackupCopy
    dump: BackupCopy | None = None


class ManageCopies:
    def __init__(self, copies: BackupCopyRepository, unit_of_work: UnitOfWork, audit_log: AuditLog, outbox: Outbox) -> None:
        self.copies = copies
        self.unit_of_work = unit_of_work
        self.audit_log = audit_log
        self.outbox = outbox

    def list(self, actor: Actor) -> list[CopyView]:
        """Every copy, newest first; a videos copy carries its dump, which is not listed on its own (answer of 2026-12-08)."""
        _require_super_admin(actor)
        everything = self._all()
        dumps = {c.paired_id: c for c in everything if c.kind == BackupKind.DATABASE and c.paired_id is not None}
        rows = [CopyView(c, dumps.get(c.id) if c.kind == BackupKind.VIDEOS else None) for c in everything if is_listed(c)]
        return sorted(rows, key=lambda row: row.copy.started_at, reverse=True)

    def delete(self, actor: Actor, copy_ids: list[UUID]) -> int:
        """Delete these copies, with what goes with them; returns how many listed copies go.

        Why it exists:
            Only the worker sees the destination folders. Copies with files are
            marked ``deleting`` and ``CopiesDeletionRequested`` asks the worker
            to remove them; a failed copy has no files, so its row goes now.
            Each listed copy leaves an audit entry with its path.

        Raises:
            BackupPermissionError: the actor is not a super admin.
            CopyNotFoundError, CopyRunningError, NotLastCopyError: see ``plan_deletion``.
        """
        _require_super_admin(actor)
        deletion = plan_deletion(self._all(), copy_ids)
        for copy in deletion.at_once:
            self.copies.remove(copy.id)
        for copy in deletion.by_worker:
            copy.status, copy.error = BackupStatus.DELETING, None
            self.copies.save(copy)
        if deletion.by_worker:
            self.outbox.add(CopiesDeletionRequested(copy_ids=[copy.id for copy in deletion.by_worker]))
        for copy in deletion.listed:
            self.audit_log.record(
                AuditEntry(
                    actor_id=actor.id,
                    actor_name=actor.name or "",
                    action="backups.copy.delete",
                    entity_type="backup_copy",
                    entity_id=str(copy.id),
                    metadata={
                        "kind": copy.kind.value,
                        "path": copy.path,
                        "started_at": copy.started_at.isoformat(),
                        "destination": copy.destination_name,
                    },
                )
            )
        self.unit_of_work.commit()
        return len(deletion.listed)

    def _all(self) -> list[BackupCopy]:
        return self.copies.of_kind(BackupKind.DATABASE) + self.copies.of_kind(BackupKind.VIDEOS)


class RemoveCopies:
    """Runs ``backups.copies.delete`` in the worker."""

    def __init__(
        self,
        copies: BackupCopyRepository,
        storage: BackupStorage,
        unit_of_work: UnitOfWork,
        lock: DistributedLock,
    ) -> None:
        self.copies = copies
        self.storage = storage
        self.unit_of_work = unit_of_work
        self.lock = lock

    def execute(self, copy_ids: list[UUID]) -> None:
        """Remove the files of these copies, then their rows.

        Why it exists:
            Each kind is removed holding the lock of its copy, so a copy being
            made never loses its chain halfway. Videos copies go newest first:
            if one cannot be removed, it and the older ones stay, marked with
            the error, and can be deleted again (answer of 2026-12-08). A
            folder that is not there counts as removed only when its
            destination is; otherwise the destination is not mounted and the
            copy is not touched. Copies no longer ``deleting`` are skipped.

        Raises:
            BackupBusyError: a copy of that kind is being made; the step is retried later.
        """
        wanted = set(copy_ids)
        everything = self.copies.of_kind(BackupKind.DATABASE) + self.copies.of_kind(BackupKind.VIDEOS)
        marked = [c for c in everything if c.id in wanted and c.status == BackupStatus.DELETING]
        with_videos = [c for c in marked if c.kind == BackupKind.VIDEOS or c.paired_id is not None]
        alone = [c for c in marked if c not in with_videos]
        if with_videos:
            self._under(videos.LOCK_NAME, lambda: self._remove_videos(with_videos))
        if alone:
            self._under(database.LOCK_NAME, lambda: self._remove_dumps(alone))

    def _under(self, lock_name: str, work: Callable[[], None]) -> None:
        handle = self.lock.acquire(lock_name)
        if handle is None:
            raise BackupBusyError(lock_name)
        with handle:
            work()
            self.unit_of_work.commit()

    def _remove_videos(self, marked: list[BackupCopy]) -> None:
        dumps = {c.paired_id: c for c in marked if c.kind == BackupKind.DATABASE}
        newest_first = sorted((c for c in marked if c.kind == BackupKind.VIDEOS), key=lambda c: c.started_at, reverse=True)
        for index, copy in enumerate(newest_first):
            safe = videos.is_copy_folder(copy.path)  # checked first: a short path has no …/videos folder
            kind_folder = PurePosixPath(copy.path).parents[1] if safe else PurePosixPath(copy.path)
            problem = self._remove(copy.path, kind_folder, safe, True)
            if problem:
                for left in newest_first[index:]:
                    self._keep(left, problem)
                    if left.id in dumps:
                        self._keep(dumps.pop(left.id), problem)
                return
            self.copies.remove(copy.id)
            if copy.id in dumps:
                self.copies.remove(dumps.pop(copy.id).id)
        for orphan in dumps.values():  # its videos copy was already gone
            self.copies.remove(orphan.id)

    def _remove_dumps(self, marked: list[BackupCopy]) -> None:
        for copy in marked:
            path = PurePosixPath(copy.path)
            problem = self._remove(copy.path, path.parent, path.name.endswith(".sql.gz"), False)
            if problem:
                self._keep(copy, problem)
            else:
                self.copies.remove(copy.id)

    def _remove(self, path: str, kind_folder: PurePosixPath, safe: bool, folder: bool) -> str | None:
        """Remove a copy's file or folder; the reason it could not be, or None."""
        if not safe:
            return f"La ruta {path} no tiene la forma de una copia: no se borra"
        if not self.storage.exists(path):
            if self.storage.exists(str(kind_folder)):
                return None  # already gone
            return f"No se encuentra {kind_folder}: ¿está montado el destino en el worker?"
        try:
            if folder:
                self.storage.remove_folder(path)
            else:
                self.storage.remove(path)
        except (BackupStorageError, OSError) as error:
            return f"No se pudo borrar {path}: {error}"
        if self.storage.exists(path):
            return f"No se pudo borrar {path}"
        return None

    def _keep(self, copy: BackupCopy, problem: str) -> None:
        copy.error = problem[:500]
        self.copies.save(copy)
        logger.error("Backup copy not deleted copy_id=%s error=%s", copy.id, problem)
