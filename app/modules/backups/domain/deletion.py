"""Deleting copies by hand and the command that restores one (B-080 phase C, answers of 2026-12-08)."""

import shlex
from dataclasses import dataclass, field
from uuid import UUID

from app.modules.backups.domain.model import (
    BackupCopy,
    BackupKind,
    BackupStatus,
    CopyNotFoundError,
    CopyRunningError,
    NotLastCopyError,
)


def is_listed(copy: BackupCopy) -> bool:
    """The list shows every copy except the dump made by a videos copy, which belongs to it."""
    return not (copy.kind == BackupKind.DATABASE and copy.paired_id is not None)


def is_full(copy: BackupCopy) -> bool:
    return copy.kind == BackupKind.VIDEOS and (copy.chain_id is None or copy.chain_id == copy.id)


def restore_command(copy: BackupCopy) -> str:
    """What to run in the worker to restore a completed copy; by path, so it works with the database lost."""
    if copy.status != BackupStatus.COMPLETED:
        return ""
    return f"app restore {shlex.quote(copy.path)}"


@dataclass(frozen=True)
class Deletion:
    """What a deletion touches: ``at_once`` are failed copies, with no files, whose rows go now; ``by_worker`` have
    files the worker removes first. Both include the dumps paired with the videos copies."""

    at_once: list[BackupCopy] = field(default_factory=list)
    by_worker: list[BackupCopy] = field(default_factory=list)

    @property
    def listed(self) -> list[BackupCopy]:
        return sorted((c for c in self.at_once + self.by_worker if is_listed(c)), key=lambda c: c.started_at)


def plan_deletion(copies: list[BackupCopy], selected_ids: list[UUID]) -> Deletion:
    """Which copies go when these are selected for deletion.

    Why it exists:
        A videos incremental only holds what changed, so every newer copy of
        its chain needs it. Selecting a full copy takes its whole chain;
        an incremental goes alone only if every newer copy of its chain that
        has files is selected too. A failed copy has no files and nothing
        depends on it, so it can always go. Copies still being made are never
        touched, nor a chain with one of them. The dump of a videos copy goes
        with it.

    Raises:
        CopyNotFoundError: an id is not a listed copy.
        CopyRunningError: a selected copy, or one of the chain it takes, is still being made.
        NotLastCopyError: an incremental has a newer copy with files that is not selected.
    """
    by_id = {copy.id: copy for copy in copies}
    selected = []
    for copy_id in selected_ids:
        copy = by_id.get(copy_id)
        if copy is None or not is_listed(copy):
            raise CopyNotFoundError(str(copy_id))
        if copy.status == BackupStatus.RUNNING:
            raise CopyRunningError(str(copy_id))
        selected.append(copy)

    targets: dict[UUID, BackupCopy] = {}
    for copy in selected:
        if is_full(copy) and copy.chain_id is not None:
            chain = [c for c in copies if c.kind == BackupKind.VIDEOS and c.chain_id == copy.chain_id]
            if any(c.status == BackupStatus.RUNNING for c in chain):
                raise CopyRunningError(str(copy.id))
            targets.update((c.id, c) for c in chain)
        else:
            targets[copy.id] = copy

    for copy in selected:
        if copy.kind != BackupKind.VIDEOS or is_full(copy) or copy.status == BackupStatus.FAILED:
            continue
        newer = [
            c for c in copies
            if c.kind == BackupKind.VIDEOS and c.chain_id == copy.chain_id and c.started_at > copy.started_at
            and c.status != BackupStatus.FAILED and c.id not in targets
        ]
        if any(c.status == BackupStatus.RUNNING for c in newer):
            raise CopyRunningError(str(copy.id))
        if newer:
            raise NotLastCopyError(str(copy.id))

    video_ids = {c.id for c in targets.values() if c.kind == BackupKind.VIDEOS}
    for c in copies:
        if c.kind == BackupKind.DATABASE and c.paired_id in video_ids:
            targets[c.id] = c
    ordered = sorted(targets.values(), key=lambda c: c.started_at)
    return Deletion(
        at_once=[c for c in ordered if _has_no_files(c, targets)],
        by_worker=[c for c in ordered if not _has_no_files(c, targets)],
    )


def _has_no_files(copy: BackupCopy, targets: dict[UUID, BackupCopy]) -> bool:
    """A failed copy's file or folder was removed when it failed; a paired dump lives in its videos copy's folder."""
    if copy.kind == BackupKind.DATABASE and copy.paired_id in targets:
        return targets[copy.paired_id].status == BackupStatus.FAILED
    return copy.status == BackupStatus.FAILED
