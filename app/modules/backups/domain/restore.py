"""Restoring a copy (B-080, decision 38c): which files make it, and what changes in the videos storage."""

from dataclasses import dataclass, field

from app.modules.backups.domain.model import BackupKind
from app.modules.backups.domain.videos import FileEntry, Manifest, SourceFile


class RestoreError(Exception):
    """The copy cannot be restored; the message, in Spanish, says why. Nothing was touched."""


@dataclass(frozen=True)
class RestoreFile:
    """A file of the videos storage as the copy holds it: ``source_root/path`` in the destination."""

    path: str
    source_root: str
    size: int
    mtime_ns: int
    sha256: str


@dataclass(frozen=True)
class RestorePlan:
    """What ``app restore`` will put back, read from the destination alone (it must work without the database)."""

    kind: BackupKind
    path: str
    instance: str
    created_at: str
    database: str  # the dump to load: the copy itself, or the one paired with the videos copy
    database_sha256: str | None
    chain: list[str] = field(default_factory=list)  # videos copy folders applied, oldest first
    files: list[RestoreFile] = field(default_factory=list)

    @property
    def files_bytes(self) -> int:
        return sum(entry.size for entry in self.files)


def restore_chain(selected: str, copies: list[tuple[str, Manifest]]) -> list[tuple[str, Manifest]]:
    """The copies to apply for ``selected``: the last full copy up to it and the incrementals between, in order.

    ``copies`` are the copy folders of one chain folder with their manifests. Folder names are their start times
    (``AAAAMMDDTHHMMSSZ``), so sorting by folder sorts by time.

    Raises:
        RestoreError: ``selected`` is not among them, no full copy comes before it, or a copy is from another chain.
    """
    ordered = sorted(copies, key=lambda item: item[0])
    position = next((index for index, (folder, _) in enumerate(ordered) if folder == selected), None)
    if position is None:
        raise RestoreError(f"No se encuentra la copia {selected}")
    upto = ordered[: position + 1]
    start = next((index for index in range(len(upto) - 1, -1, -1) if upto[index][1].full), None)
    if start is None:
        raise RestoreError("A la cadena le falta su copia completa: no se puede restaurar")
    chain = upto[start:]
    chain_id = chain[-1][1].chain_id
    strangers = [folder for folder, manifest in chain if manifest.chain_id != chain_id]
    if strangers:
        raise RestoreError(f"La copia {strangers[0]} es de otra cadena: no se puede restaurar")
    return chain


def chain_files(chain: list[tuple[str, Manifest]], files_folder: str) -> dict[str, RestoreFile]:
    """The files the storage must hold after the chain, each with the copy folder it is read from.

    Like ``chain_state``, but remembering where each entry lives: a file not changed since the full copy is read
    from the full copy.
    """
    state: dict[str, RestoreFile] = {}
    for folder, manifest in chain:
        if manifest.full:
            state = {}
        for path in manifest.deleted:
            state.pop(path, None)
        root = f"{folder.rstrip('/')}/{files_folder}"
        for entry in manifest.files:
            state[entry.path] = _from_entry(entry, root)
    return state


def _from_entry(entry: FileEntry, root: str) -> RestoreFile:
    return RestoreFile(entry.path, root, entry.size, entry.mtime_ns, entry.sha256)


@dataclass(frozen=True)
class TargetChanges:
    """What the videos storage needs to look like the copy."""

    to_copy: list[RestoreFile]
    to_delete: list[str]
    unchanged: int


def target_changes(current: list[SourceFile], wanted: list[RestoreFile]) -> TargetChanges:
    """Compare the storage with the copy: a file with the same size and modification time is left alone.

    Files the copy does not have are deleted, so clips uploaded after the copy go away with their rows.
    """
    present = {source.path: source for source in current}
    to_copy, unchanged = [], 0
    for entry in sorted(wanted, key=lambda item: item.path):
        known = present.get(entry.path)
        if known is not None and (known.size, known.mtime_ns) == (entry.size, entry.mtime_ns):
            unchanged += 1
        else:
            to_copy.append(entry)
    keep = {entry.path for entry in wanted}
    to_delete = sorted(path for path in present if path not in keep)
    return TargetChanges(to_copy=to_copy, to_delete=to_delete, unchanged=unchanged)
