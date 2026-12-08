"""Backup destinations and the record of copies (B-080, decision 38)."""

import re
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from uuid import UUID, uuid4

INSTANCE_NAME_PATTERN = r"^[a-z0-9][a-z0-9-]{0,62}$"


class BackupKind(StrEnum):
    DATABASE = "database"
    VIDEOS = "videos"


class BackupStatus(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    DELETING = "deleting"  # asked from the backoffice; the worker removes its files, then the row (B-080 phase C)


class BackupError(Exception):
    """Base of the errors of backups; the backoffice turns each one into a message."""


class InvalidDestinationError(BackupError):
    pass


class DestinationNotFoundError(BackupError):
    pass


class DestinationInUseError(BackupError):
    """A destination marked for a kind of copy cannot be deleted."""


class BackupPermissionError(BackupError):
    """Only a super admin manages backups (answer of 2026-12-01)."""


class CopyNotFoundError(BackupError):
    """No copy with that id is shown in the list (deleted meanwhile, or a dump that belongs to a videos copy)."""


class CopyRunningError(BackupError):
    """A copy still being made, or one of its chain, cannot be deleted."""


class NotLastCopyError(BackupError):
    """Only the last copy of a videos chain can be deleted alone: the newer ones need it to be restored."""


class BackupBusyError(BackupError):
    """A copy of that kind is being made; the deletion waits for it (the flow step is retried)."""


class NoDestinationError(BackupError):
    """No destination is marked for that kind of copy."""

    def __init__(self, kind: BackupKind) -> None:
        super().__init__(f"No destination for {kind} backups")
        self.kind = kind


@dataclass
class Destination:
    """A folder mounted in the worker where copies are written (decision 38a).

    ``for_database`` and ``for_videos`` say which kinds of copy go there now: each kind has
    at most one destination. ``checked_at`` and ``check_error`` are the worker's last check.
    """

    name: str
    folder: str
    for_database: bool = False
    for_videos: bool = False
    id: UUID = field(default_factory=uuid4)
    checked_at: datetime | None = None
    check_error: str | None = None

    def serves(self, kind: BackupKind) -> bool:
        return self.for_database if kind == BackupKind.DATABASE else self.for_videos


def validate_destination(name: str, folder: str) -> tuple[str, str]:
    """The trimmed name and folder, or InvalidDestinationError (empty name, or a folder that is not absolute)."""
    name, folder = name.strip(), folder.strip()
    if not name or len(name) > 100:
        raise InvalidDestinationError("A destination needs a name of 1 to 100 characters")
    if not folder.startswith("/") or len(folder) > 500 or "\x00" in folder:
        raise InvalidDestinationError("A destination folder must be an absolute path")
    return name, folder.rstrip("/") or "/"


def is_instance_name(value: str) -> bool:
    return re.fullmatch(INSTANCE_NAME_PATTERN, value) is not None


@dataclass
class BackupCopy:
    """One copy in the record: where it is, how big, its checksum and how it ended (decision 38a).

    ``path`` is absolute, so a copy can be found even after its destination is deleted (a file for a database
    copy, a folder for a videos copy). ``paired_id`` is the copy of the other kind made with it: a videos copy
    and the database dump it makes first point to each other. ``chain_id`` groups a full videos copy (whose
    ``chain_id`` is its own id) with its incrementals.
    """

    kind: BackupKind
    destination_id: UUID
    destination_name: str
    path: str
    started_at: datetime
    id: UUID = field(default_factory=uuid4)
    status: BackupStatus = BackupStatus.RUNNING
    finished_at: datetime | None = None
    size_bytes: int | None = None
    checksum: str | None = None
    error: str | None = None
    paired_id: UUID | None = None
    chain_id: UUID | None = None


def copies_to_prune(copies: list[BackupCopy], maximum: int) -> list[BackupCopy]:
    """The standalone copies that go once a new one is completed: past the newest ``maximum`` completed ones.

    Why it exists:
        Decision 38a keeps a maximum of copies per kind. Only completed copies
        count; failed ones older than the oldest kept copy go with them, and
        newer failed ones stay so their error can be seen (answer of
        2026-12-01). A copy paired with one of the other kind belongs to it and
        is not counted here; running copies are never touched.
    """
    standalone = [copy for copy in copies if copy.paired_id is None and copy.status != BackupStatus.RUNNING]
    completed = sorted(
        (copy for copy in standalone if copy.status == BackupStatus.COMPLETED),
        key=lambda copy: copy.started_at,
        reverse=True,
    )
    kept = completed[: max(maximum, 1)]
    if not kept:
        return []
    oldest_kept = kept[-1].started_at
    return [
        copy
        for copy in standalone
        if copy not in kept and (copy.status == BackupStatus.COMPLETED or copy.started_at < oldest_kept)
    ]
