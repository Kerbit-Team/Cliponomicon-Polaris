"""Restoring a copy (B-080, decision 38c): which files, the checksums before touching anything, and the videos."""

import gzip
import json
import os
from datetime import datetime
from pathlib import Path

import pytest

from app.modules.backups.application.restore import KeepBackupRecord, PrepareRestore, RestoreVideos
from app.modules.backups.domain.model import BackupCopy, BackupKind, BackupStatus, Destination
from app.modules.backups.domain.restore import (
    RestoreError,
    RestoreFile,
    RestorePlan,
    chain_files,
    restore_chain,
    target_changes,
)
from app.modules.backups.domain.videos import FileEntry, Manifest, SourceFile
from app.modules.backups.infrastructure.local_storage import LocalBackupStorage
from tests.backups.test_videos import FOLDERS, World
from tests.fakes import FakeBackupCopyRepository, FakeDatabaseBackupTool, FakeDestinationRepository, FakeUnitOfWork


def manifest(copy_id: str, full: bool, files=(), deleted=(), chain: str = "c") -> Manifest:
    return Manifest("polaris", copy_id, chain, full, "", files=list(files), deleted=list(deleted))


def entry(path: str, size: int = 1) -> FileEntry:
    return FileEntry(path, size, 1, "x" * 64)


# --- the rules ---------------------------------------------------------------------


@pytest.mark.unit
def test_the_chain_to_apply_runs_from_the_last_full_copy_up_to_the_chosen_one() -> None:
    copies = [("/c/3", manifest("3", False)), ("/c/1", manifest("1", True)), ("/c/2", manifest("2", False)),
              ("/c/4", manifest("4", False))]

    assert [folder for folder, _ in restore_chain("/c/3", copies)] == ["/c/1", "/c/2", "/c/3"]


@pytest.mark.unit
def test_a_chain_without_its_full_copy_or_with_a_stranger_cannot_be_restored() -> None:
    with pytest.raises(RestoreError, match="completa"):
        restore_chain("/c/2", [("/c/2", manifest("2", False))])
    with pytest.raises(RestoreError, match="otra cadena"):
        restore_chain("/c/2", [("/c/1", manifest("1", True, chain="a")), ("/c/2", manifest("2", False, chain="b"))])
    with pytest.raises(RestoreError, match="No se encuentra"):
        restore_chain("/c/9", [("/c/1", manifest("1", True))])


@pytest.mark.unit
def test_each_file_is_read_from_the_copy_that_last_wrote_it() -> None:
    chain = [
        ("/c/1", manifest("1", True, [entry("originals/a"), entry("originals/b")])),
        ("/c/2", manifest("2", False, [entry("originals/c")], deleted=["originals/a"])),
        ("/c/3", manifest("3", False, [entry("originals/b", size=2)])),
    ]

    files = chain_files(chain, "files")

    assert {path: (f.source_root, f.size) for path, f in files.items()} == {
        "originals/b": ("/c/3/files", 2),
        "originals/c": ("/c/2/files", 1),
    }


@pytest.mark.unit
def test_the_storage_keeps_what_matches_gets_what_differs_and_loses_what_the_copy_lacks() -> None:
    wanted = [RestoreFile("same", "/r", 5, 7, "s"), RestoreFile("changed", "/r", 5, 7, "s"), RestoreFile("new", "/r", 1, 1, "s")]
    current = [SourceFile("same", 5, 7), SourceFile("changed", 5, 8), SourceFile("later", 1, 1)]

    changes = target_changes(current, wanted)

    assert [f.path for f in changes.to_copy] == ["changed", "new"]
    assert changes.to_delete == ["later"] and changes.unchanged == 1


# --- a database copy -----------------------------------------------------------------


def database_copy(tmp_path: Path, content: bytes = b"-- dump\n") -> str:
    path = tmp_path / "nas" / "polaris" / "database" / "20261208T033000Z.sql.gz"
    path.parent.mkdir(parents=True)
    path.write_bytes(gzip.compress(content))
    return str(path)


def prepare(tool=None) -> PrepareRestore:
    return PrepareRestore(LocalBackupStorage(), FOLDERS, tool or FakeDatabaseBackupTool())


@pytest.mark.unit
def test_a_database_copy_is_read_to_the_end_and_compared_with_the_record(tmp_path) -> None:
    path = database_copy(tmp_path)

    plan = prepare().execute(path)

    assert (plan.kind, plan.database, plan.instance, plan.created_at) == (
        BackupKind.DATABASE, path, "polaris", "20261208T033000Z"
    )
    assert prepare().execute(path, recorded_checksum=plan.database_sha256).database == path
    assert prepare().execute(path.replace("/polaris/", "//polaris/")).database == path
    with pytest.raises(RestoreError, match="checksum"):
        prepare().execute(path, recorded_checksum="0" * 64)


@pytest.mark.unit
def test_a_damaged_dump_or_a_path_that_is_not_a_copy_stops_before_anything(tmp_path) -> None:
    path = Path(database_copy(tmp_path))
    path.write_bytes(path.read_bytes()[:-6])  # cut short
    with pytest.raises(RestoreError, match="dañado"):
        prepare().execute(str(path))

    elsewhere = tmp_path / "dump.sql.gz"
    elsewhere.write_bytes(gzip.compress(b"x"))
    with pytest.raises(RestoreError, match="no es una copia de la base"):
        prepare().execute(str(elsewhere))
    with pytest.raises(RestoreError, match="montado"):
        prepare().execute(str(tmp_path / "missing.sql.gz"))
    with pytest.raises(RestoreError, match="no es una copia"):
        prepare().execute(str(tmp_path))


@pytest.mark.unit
def test_a_dump_of_another_engine_stops_before_anything(tmp_path) -> None:
    tool = FakeDatabaseBackupTool(check_error="El volcado es de PostgreSQL y esta instancia usa MySQL")

    with pytest.raises(RestoreError, match="PostgreSQL y esta instancia usa MySQL"):
        prepare(tool).execute(database_copy(tmp_path))
    assert tool.loaded == []


# --- a videos copy -------------------------------------------------------------------


def three_copies(tmp_path: Path) -> tuple[World, list]:
    world = World(tmp_path)
    world.put("originals/a/original.mp4", b"clip a")
    world.put("originals/b/original.mp4", b"clip b")
    full = world.run(0)
    world.put("originals/c/original.mp4", b"clip c")
    (world.storage_root / "originals/a/original.mp4").unlink()
    middle = world.run(7)
    world.put("originals/d/original.mp4", b"clip d")
    last = world.run(14)
    return world, [full, middle, last]


@pytest.mark.unit
def test_a_videos_copy_brings_its_chain_its_dump_and_every_checksum_is_read(tmp_path) -> None:
    _world, (full, middle, _last) = three_copies(tmp_path)
    seen = []

    plan = prepare().execute(middle.path + "/", progress=lambda done, total: seen.append((done, total)))

    assert plan.kind == BackupKind.VIDEOS and plan.chain == [full.path, middle.path]
    assert plan.database == f"{middle.path}/database.sql.gz"
    assert sorted(f.path for f in plan.files) == ["originals/b/original.mp4", "originals/c/original.mp4"]
    assert {f.path: f.source_root for f in plan.files}["originals/b/original.mp4"] == f"{full.path}/files"
    assert seen[-1] == (3, 3)


@pytest.mark.unit
def test_a_changed_or_missing_file_anywhere_in_the_chain_stops_the_restore(tmp_path) -> None:
    _world, (full, middle, _last) = three_copies(tmp_path)
    copied = Path(full.path) / "files" / "originals/b/original.mp4"
    copied.write_bytes(b"clip B")  # same size, other bytes
    with pytest.raises(RestoreError, match="checksum"):
        prepare().execute(middle.path)

    copied.unlink()
    with pytest.raises(RestoreError, match="Falta"):
        prepare().execute(middle.path)


@pytest.mark.unit
def test_a_manifest_naming_a_file_outside_the_storage_is_refused(tmp_path) -> None:
    _world, (full, _middle, _last) = three_copies(tmp_path)
    manifest_path = Path(full.path) / "manifest.json"
    data = json.loads(manifest_path.read_text())
    data["files"][0]["path"] = "../../etc/passwd"
    manifest_path.write_text(json.dumps(data))

    with pytest.raises(RestoreError, match="fuera"):
        prepare().execute(full.path)


@pytest.mark.unit
def test_the_paired_dump_alone_is_not_a_copy_to_restore(tmp_path) -> None:
    _world, (full, _middle, _last) = three_copies(tmp_path)

    with pytest.raises(RestoreError, match="restaura la copia entera"):
        prepare().execute(f"{full.path}/database.sql.gz")


@pytest.mark.unit
def test_the_videos_storage_ends_exactly_as_the_copy(tmp_path) -> None:
    world, (_full, middle, _last) = three_copies(tmp_path)
    plan = prepare().execute(middle.path)
    root = world.storage_root
    (root / "originals/b/original.mp4").write_bytes(b"broken")  # changed after the copy
    untouched = root / "originals/c/original.mp4"
    before = untouched.stat().st_mtime_ns

    changes = RestoreVideos(LocalBackupStorage()).execute(plan, str(root), FOLDERS)

    files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    assert files == ["originals/b/original.mp4", "originals/c/original.mp4"]
    assert (root / "originals/b/original.mp4").read_bytes() == b"clip b"
    assert untouched.stat().st_mtime_ns == before and changes.unchanged == 1
    assert changes.to_delete == ["originals/d/original.mp4"]
    assert os.path.getmtime(root / "originals/b/original.mp4") == 1_700_000_000


# --- the backups record after loading ------------------------------------------------
NOW = datetime(2026, 12, 8, 12, 0)


def plan_for(path: str, database: str | None = None) -> RestorePlan:
    return RestorePlan(kind=BackupKind.VIDEOS if database else BackupKind.DATABASE, path=path, instance="polaris",
                       created_at="", database=database or path, database_sha256="s")



def record_world(destinations, copies):
    destination_repository, copy_repository = FakeDestinationRepository(destinations), FakeBackupCopyRepository(copies)
    return destination_repository, copy_repository, KeepBackupRecord(destination_repository, copy_repository, FakeUnitOfWork())


def a_copy(path: str, status=BackupStatus.COMPLETED, kind=BackupKind.DATABASE, day: int = 1) -> BackupCopy:
    return BackupCopy(kind=kind, destination_id=None, destination_name="NAS", path=path,
                      started_at=datetime(2026, 12, day), status=status)


@pytest.mark.unit
def test_the_record_from_before_the_restore_replaces_the_one_the_dump_brought() -> None:
    nas = Destination(name="NAS", folder="/backups", for_database=True, for_videos=True)
    restored_copy = a_copy("/backups/polaris/database/1.sql.gz", day=1)
    safety = a_copy("/backups/polaris/database/2.sql.gz", day=2)
    _d, _c, before = record_world([nas], [restored_copy, safety])
    record = before.read()

    # What loading the dump left: the same destination under another id, and its own copy still running.
    old_nas = Destination(name="NAS", folder="/old", for_database=True)
    running = a_copy("/backups/polaris/database/1.sql.gz", status=BackupStatus.RUNNING)
    destinations, copies, after = record_world([old_nas], [running])

    after.put_back(record, plan_for("/backups/polaris/database/1.sql.gz"), NOW)

    assert [d.id for d in destinations.list()] == [nas.id]
    assert sorted(c.path for c in copies.copies.values()) == [restored_copy.path, safety.path]
    assert all(c.status == BackupStatus.COMPLETED for c in copies.copies.values())


@pytest.mark.unit
def test_without_a_record_from_before_only_the_restored_copy_and_its_dump_are_closed() -> None:
    folder = "/backups/polaris/videos/c/20261206T043000Z"
    videos = a_copy(folder, status=BackupStatus.RUNNING, kind=BackupKind.VIDEOS)
    dump = a_copy(f"{folder}/database.sql.gz", status=BackupStatus.RUNNING)
    other = a_copy("/backups/polaris/videos/c/20261213T043000Z", status=BackupStatus.RUNNING, kind=BackupKind.VIDEOS)
    _d, copies, keep = record_world([], [videos, dump, other])

    keep.put_back(None, plan_for(folder, database=f"{folder}/database.sql.gz"), NOW)

    status = {c.path: (c.status, c.checksum) for c in copies.copies.values()}
    assert status[folder][0] == BackupStatus.COMPLETED
    assert status[f"{folder}/database.sql.gz"] == (BackupStatus.COMPLETED, "s")
    assert status[other.path][0] == BackupStatus.RUNNING  # a real interrupted copy: the next copy closes it

