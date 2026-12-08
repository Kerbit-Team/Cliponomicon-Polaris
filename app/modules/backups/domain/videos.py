"""Videos copies (B-080, decision 38b): chains of a full copy and its incrementals, and the manifest of each copy."""

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from uuid import UUID

from app.modules.backups.domain.model import BackupCopy, BackupKind, BackupStatus

MANIFEST_VERSION = 1
MANIFEST_NAME = "manifest.json"
DATABASE_NAME = "database.sql.gz"
FILES_FOLDER = "files"


@dataclass(frozen=True)
class SourceFile:
    """A file of the videos storage, as listed before copying: its path relative to the storage root."""

    path: str
    size: int
    mtime_ns: int


@dataclass(frozen=True)
class FileEntry:
    path: str
    size: int
    mtime_ns: int
    sha256: str

    def same_as(self, source: SourceFile) -> bool:
        return (self.size, self.mtime_ns) == (source.size, source.mtime_ns)


@dataclass
class Manifest:
    """What a videos copy holds, written next to it as ``manifest.json``.

    A full copy lists every file. An incremental lists only the files new or changed since the copy before it
    in its chain, and the paths deleted since then, so restoring is the full copy plus each incremental in order.
    """

    instance: str
    copy_id: str
    chain_id: str
    full: bool
    created_at: str
    database: FileEntry | None = None
    files: list[FileEntry] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    version: int = MANIFEST_VERSION

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, indent=1, sort_keys=True)

    @classmethod
    def from_json(cls, text: str) -> "Manifest":
        """Raises ValueError when the text is not a manifest this version understands."""
        try:
            data = json.loads(text)
            if data.get("version") != MANIFEST_VERSION:
                raise ValueError(f"Unknown manifest version {data.get('version')}")
            database = data.get("database")
            return cls(
                instance=data["instance"],
                copy_id=data["copy_id"],
                chain_id=data["chain_id"],
                full=bool(data["full"]),
                created_at=data["created_at"],
                database=FileEntry(**database) if database else None,
                files=[FileEntry(**entry) for entry in data["files"]],
                deleted=list(data["deleted"]),
            )
        except (KeyError, TypeError, json.JSONDecodeError) as error:
            raise ValueError(f"Not a valid manifest: {error}") from error


def chain_state(manifests: list[Manifest]) -> dict[str, FileEntry]:
    """The files a chain holds after its copies, applied in order (the full copy first)."""
    state: dict[str, FileEntry] = {}
    for manifest in manifests:
        if manifest.full:
            state = {}
        for path in manifest.deleted:
            state.pop(path, None)
        for entry in manifest.files:
            state[entry.path] = entry
    return state


@dataclass(frozen=True)
class FilePlan:
    """What a copy must do: files to copy (new or changed), entries kept from the chain, and paths deleted."""

    to_copy: list[SourceFile]
    unchanged: list[FileEntry]
    deleted: list[str]


def plan_files(sources: list[SourceFile], state: dict[str, FileEntry]) -> FilePlan:
    """Compare the storage with the chain: a file with the same size and modification time is not read again.

    With an empty ``state`` (a full copy) every file is copied and nothing counts as deleted.
    """
    to_copy, unchanged = [], []
    for source in sources:
        known = state.get(source.path)
        if known is not None and known.same_as(source):
            unchanged.append(known)
        else:
            to_copy.append(source)
    present = {source.path for source in sources}
    deleted = sorted(path for path in state if path not in present)
    return FilePlan(to_copy=to_copy, unchanged=unchanged, deleted=deleted)


@dataclass(frozen=True)
class NextVideoCopy:
    """Whether the next videos copy is full, its chain, and the completed copies of that chain so far (oldest first)."""

    full: bool
    chain_id: UUID | None
    chain: list[BackupCopy]


def next_video_copy(copies: list[BackupCopy], destination_id: UUID, maximum: int) -> NextVideoCopy:
    """Decide the next videos copy from the record (answers of 2026-12-01 and 2026-12-02).

    Why it exists:
        The current chain is the chain of the newest completed videos copy.
        The next copy starts a new chain (full) when there is none, when that
        chain is in another destination (each destination must restore on its
        own), or when it already has ``maximum`` completed copies. Otherwise it
        is an incremental of that chain. Failed copies do not count.
    """
    completed = sorted(
        (c for c in copies if c.kind == BackupKind.VIDEOS and c.status == BackupStatus.COMPLETED),
        key=lambda c: c.started_at,
    )
    if not completed:
        return NextVideoCopy(full=True, chain_id=None, chain=[])
    latest = completed[-1]
    chain = [c for c in completed if c.chain_id == latest.chain_id]
    if latest.destination_id != destination_id or latest.chain_id is None or len(chain) >= max(maximum, 1):
        return NextVideoCopy(full=True, chain_id=None, chain=[])
    return NextVideoCopy(full=False, chain_id=latest.chain_id, chain=chain)


def chains_to_drop(copies: list[BackupCopy], kept_chain: UUID) -> list[BackupCopy]:
    """Once a full copy of ``kept_chain`` is completed: every videos copy of other chains and the dumps paired with them.

    Running copies are never touched. Failed copies of the kept chain stay, so their error can be seen.
    """
    dropped = [
        c for c in copies
        if c.kind == BackupKind.VIDEOS and c.chain_id != kept_chain and c.status != BackupStatus.RUNNING
    ]
    ids = {c.id for c in dropped}
    paired = [
        c for c in copies
        if c.kind == BackupKind.DATABASE and c.paired_id in ids and c.status != BackupStatus.RUNNING
    ]
    return dropped + paired


def copy_label(started: datetime) -> str:
    return f"{started:%Y%m%dT%H%M%SZ}"
