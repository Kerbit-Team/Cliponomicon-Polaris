"""The videos copy (B-080, decision 38b): plain files in chains of a full copy and its incrementals."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath
from uuid import uuid4

from app.modules.backups.application.database import BackupFailedError
from app.modules.backups.domain.model import BackupCopy, BackupKind, BackupStatus, NoDestinationError
from app.modules.backups.domain.ports import (
    BackupCopyRepository,
    BackupStorage,
    BackupStorageError,
    DatabaseBackupError,
    DatabaseBackupTool,
    DestinationRepository,
)
from app.modules.backups.domain.videos import (
    DATABASE_NAME,
    FILES_FOLDER,
    MANIFEST_NAME,
    FileEntry,
    Manifest,
    chain_state,
    chains_to_drop,
    copy_label,
    next_video_copy,
    plan_files,
)
from app.shared.domain.locks import DistributedLock
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)

LOCK_NAME = "backups.videos"
INTERRUPTED = "Interrumpida: el worker se paró durante la copia"


@dataclass(frozen=True)
class VideoBackupPolicy:
    """What «Copias de seguridad» says, read again on every run."""

    instance_name: str
    maximum: int


@dataclass(frozen=True)
class VideoSources:
    """Where the clip files are and which of its folders are copied (given by media)."""

    root: str
    folders: tuple[str, ...]


class BackupVideos:
    """Runs ``backups.videos.run``."""

    def __init__(
        self,
        destinations: DestinationRepository,
        copies: BackupCopyRepository,
        tool: DatabaseBackupTool,
        storage: BackupStorage,
        unit_of_work: UnitOfWork,
        lock: DistributedLock,
        policy: Callable[[], VideoBackupPolicy],
        sources: Callable[[], VideoSources],
        now: Callable[[], datetime],
    ) -> None:
        self.destinations = destinations
        self.copies = copies
        self.tool = tool
        self.storage = storage
        self.unit_of_work = unit_of_work
        self.lock = lock
        self.policy = policy
        self.sources = sources
        self.now = now

    def execute(self) -> BackupCopy | None:
        """Copy the clip files, with a database dump made first, as a full copy or an incremental of the chain.

        Why it exists:
            The dump goes first, so files uploaded during the copy are extra
            rather than missing on restore. Both copies are recorded as
            ``running`` before starting and point to each other. A failure
            removes the copy's folder and records both as failed. Once a full
            copy is completed, the previous chain goes: rows in the commit,
            folders after it. With the lock held, a copy still ``running`` is
            one whose worker died: it is closed as failed and its folder
            removed. Another run already holding the lock means this one does
            nothing and returns None.

        Raises:
            NoDestinationError: no destination is marked «Para vídeos».
            BackupFailedError: the dump, the storage or the destination failed (the copies are recorded).
        """
        handle = self.lock.acquire(LOCK_NAME)
        if handle is None:
            logger.info("A videos backup is already running, this one is skipped")
            return None
        with handle:
            return self._run()

    def _run(self) -> BackupCopy:
        self._close_interrupted()
        destination = self.destinations.for_kind(BackupKind.VIDEOS)
        if destination is None:
            raise NoDestinationError(BackupKind.VIDEOS)
        policy = self.policy()
        videos = self.copies.of_kind(BackupKind.VIDEOS)
        decision = next_video_copy(videos, destination.id, policy.maximum)
        state = self._state(decision.chain) if not decision.full else {}
        full = decision.full or state is None
        state = state or {}

        started = self.now()
        copy_id = uuid4()
        chain_id = copy_id if full else decision.chain_id
        relative = f"{policy.instance_name}/videos/{chain_id}/{copy_label(started)}"
        dump_id = uuid4()
        copy = BackupCopy(
            kind=BackupKind.VIDEOS,
            destination_id=destination.id,
            destination_name=destination.name,
            path=f"{destination.folder.rstrip('/')}/{relative}",
            started_at=started,
            id=copy_id,
            chain_id=chain_id,
            paired_id=dump_id,
        )
        dump = BackupCopy(
            kind=BackupKind.DATABASE,
            destination_id=destination.id,
            destination_name=destination.name,
            path=f"{copy.path}/{DATABASE_NAME}",
            started_at=started,
            id=dump_id,
            paired_id=copy_id,
        )
        self.copies.save(copy)
        self.copies.save(dump)
        self.unit_of_work.commit()

        folder: Path | None = None
        try:
            folder = self.storage.prepare_folder(destination.folder, relative)
            copy.path, dump.path = str(folder), str(folder / DATABASE_NAME)
            self.tool.dump(folder / DATABASE_NAME)
            dump.size_bytes, dump.checksum = self.storage.describe(folder / DATABASE_NAME)
            dump.status, dump.finished_at = BackupStatus.COMPLETED, self.now()
            manifest, copied_bytes = self._copy_files(folder, policy, copy, full, state, dump)
            self.storage.write_text(folder / MANIFEST_NAME, manifest.to_json())
            manifest_size, copy.checksum = self.storage.describe(folder / MANIFEST_NAME)
            copy.size_bytes = copied_bytes + dump.size_bytes + manifest_size
        except (DatabaseBackupError, BackupStorageError, OSError) as error:
            if folder is not None:  # only the folder this run created
                self._remove(str(folder))
            message, finished = str(error)[:500], self.now()
            for record in (copy, dump):
                record.status, record.error, record.finished_at = BackupStatus.FAILED, message, finished
                self.copies.save(record)
            self.unit_of_work.commit()
            logger.error("Videos backup failed copy_id=%s error=%s", copy.id, message)
            raise BackupFailedError(message) from error

        copy.status, copy.finished_at = BackupStatus.COMPLETED, self.now()
        self.copies.save(copy)
        self.copies.save(dump)
        doomed = (
            chains_to_drop(self.copies.of_kind(BackupKind.VIDEOS) + self.copies.of_kind(BackupKind.DATABASE), chain_id)
            if full
            else []
        )
        for old in doomed:
            self.copies.remove(old.id)
        self.unit_of_work.commit()
        for old in doomed:  # folders cannot be rolled back: after the commit
            if old.kind == BackupKind.VIDEOS:
                self._remove(old.path)
        logger.info(
            "Videos backup completed copy_id=%s full=%s size_bytes=%s dropped=%s",
            copy.id, full, copy.size_bytes, len(doomed),
        )
        return copy

    def _copy_files(self, folder, policy, copy, full, state, dump) -> tuple[Manifest, int]:
        sources = self.sources()
        plan = plan_files(self.storage.list_files(sources.root, sources.folders), state)
        copied = []
        for source in plan.to_copy:
            try:
                sha256 = self.storage.copy_file(sources.root, source.path, folder / FILES_FOLDER)
            except FileNotFoundError:  # deleted since it was listed (a clip removed meanwhile): not in this copy
                logger.info("A file went away during the videos backup path=%s", source.path)
                continue
            copied.append(FileEntry(source.path, source.size, source.mtime_ns, sha256))
        manifest = Manifest(
            instance=policy.instance_name,
            copy_id=str(copy.id),
            chain_id=str(copy.chain_id),
            full=full,
            created_at=copy.started_at.isoformat() + "Z",
            database=FileEntry(DATABASE_NAME, dump.size_bytes, 0, dump.checksum),
            files=copied,
            deleted=[] if full else plan.deleted,
        )
        return manifest, sum(entry.size for entry in copied)

    def _state(self, chain: list[BackupCopy]) -> dict[str, FileEntry] | None:
        """What the chain holds, from its manifests; None (start a new chain) if one cannot be read."""
        manifests = []
        for previous in chain:
            try:
                manifests.append(Manifest.from_json(self.storage.read_text(f"{previous.path}/{MANIFEST_NAME}")))
            except (BackupStorageError, ValueError) as error:
                logger.warning(
                    "A manifest of the chain cannot be read, a full copy starts copy_id=%s error=%s", previous.id, error
                )
                return None
        return chain_state(manifests)

    def _close_interrupted(self) -> None:
        stale = [
            c for c in self.copies.of_kind(BackupKind.VIDEOS) + self.copies.of_kind(BackupKind.DATABASE)
            if c.status == BackupStatus.RUNNING and (c.kind == BackupKind.VIDEOS or c.paired_id is not None)
        ]
        for record in stale:
            record.status, record.error, record.finished_at = BackupStatus.FAILED, INTERRUPTED, self.now()
            self.copies.save(record)
        if stale:
            self.unit_of_work.commit()
        for record in stale:
            if record.kind == BackupKind.VIDEOS:
                self._remove(record.path)
                logger.warning("Interrupted videos backup closed copy_id=%s", record.id)

    def _remove(self, path: str) -> None:
        """Remove a copy's folder, but only one shaped ``…/videos/<chain>/<copy>``: a wrong path in a row must never empty a destination."""
        if not is_copy_folder(path):
            logger.error("Refused to remove a folder that is not a videos copy path=%s", path)
            return
        self.storage.remove_folder(path)


def is_copy_folder(path: str) -> bool:
    parts = PurePosixPath(path).parts
    return len(parts) >= 4 and parts[-3] == "videos" and ".." not in parts
