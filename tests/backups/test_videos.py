"""The videos copy (B-080, decision 38b): chains, incrementals, the manifest, failures and dropping the old chain."""

import gzip
import hashlib
import json
import os
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app.modules.backups.application.database import BackupFailedError
from app.modules.backups.application.videos import (
    INTERRUPTED,
    is_copy_folder,
    LOCK_NAME,
    BackupVideos,
    VideoBackupPolicy,
    VideoSources,
)
from app.modules.backups.domain.model import BackupCopy, BackupKind, BackupStatus, Destination, NoDestinationError
from app.modules.backups.domain.videos import FileEntry, Manifest, SourceFile, chain_state, plan_files
from app.modules.backups.infrastructure.local_storage import LocalBackupStorage
from tests.fakes import (
    FakeBackupCopyRepository,
    FakeDatabaseBackupTool,
    FakeDestinationRepository,
    FakeDistributedLock,
    FakeUnitOfWork,
)

T0 = datetime(2026, 12, 6, 3, 30)
FOLDERS = ("originals", "variants", "thumbnails")


def entry(path: str, size: int = 1, mtime: int = 1) -> FileEntry:
    return FileEntry(path, size, mtime, "x" * 64)


@pytest.mark.unit
def test_the_state_of_a_chain_is_its_full_copy_plus_each_incremental_in_order() -> None:
    full = Manifest("polaris", "1", "1", True, "", files=[entry("a"), entry("b")])
    first = Manifest("polaris", "2", "1", False, "", files=[entry("c")], deleted=["a"])
    second = Manifest("polaris", "3", "1", False, "", files=[entry("b", size=2)])

    assert chain_state([full, first, second]) == {"b": entry("b", size=2), "c": entry("c")}


@pytest.mark.unit
def test_only_new_or_changed_files_are_copied_and_missing_ones_count_as_deleted() -> None:
    state = {"same": entry("same", 5, 7), "changed": entry("changed", 5, 7), "gone": entry("gone")}
    sources = [SourceFile("same", 5, 7), SourceFile("changed", 5, 8), SourceFile("new", 1, 1)]

    plan = plan_files(sources, state)

    assert [s.path for s in plan.to_copy] == ["changed", "new"]
    assert [e.path for e in plan.unchanged] == ["same"] and plan.deleted == ["gone"]


@pytest.mark.unit
def test_a_manifest_reads_back_what_it_wrote_and_refuses_other_versions() -> None:
    manifest = Manifest("polaris", "1", "1", False, "2026-12-06T03:30:00Z", entry("database.sql.gz"),
                        [entry("originals/a/original.mp4")], ["thumbnails/b/thumbnail.jpg"])

    assert Manifest.from_json(manifest.to_json()) == manifest
    with pytest.raises(ValueError):
        Manifest.from_json(json.dumps({"version": 99}))


class World:
    def __init__(self, tmp_path: Path, maximum: int = 3) -> None:
        self.storage_root = tmp_path / "videos"
        for folder in (*FOLDERS, "processing_tmp"):
            (self.storage_root / folder).mkdir(parents=True)
        self.nas, self.usb = tmp_path / "nas", tmp_path / "usb"
        self.nas.mkdir()
        self.usb.mkdir()
        self.destination = Destination(name="NAS", folder=str(self.nas), for_videos=True)
        self.destinations = FakeDestinationRepository([self.destination])
        self.copies = FakeBackupCopyRepository()
        self.tool = FakeDatabaseBackupTool()
        self.lock = FakeDistributedLock()
        self.clock = [T0]
        self.maximum = maximum
        self.backup = BackupVideos(
            self.destinations, self.copies, self.tool, LocalBackupStorage(), FakeUnitOfWork(), self.lock,
            lambda: VideoBackupPolicy(instance_name="polaris", maximum=self.maximum),
            lambda: VideoSources(root=str(self.storage_root), folders=FOLDERS), lambda: self.clock[0],
        )

    def put(self, relative: str, content: bytes, mtime: int = 1_700_000_000) -> None:
        path = self.storage_root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        os.utime(path, (mtime, mtime))

    def run(self, days: int = 0):
        self.clock[0] = T0 + timedelta(days=days)
        return self.backup.execute()

    def manifest(self, copy: BackupCopy) -> Manifest:
        return Manifest.from_json((Path(copy.path) / "manifest.json").read_text())

    def videos(self) -> list[BackupCopy]:
        return self.copies.of_kind(BackupKind.VIDEOS)


@pytest.mark.unit
def test_the_first_copy_is_full_with_its_paired_dump_and_a_manifest_whose_checksums_match(tmp_path) -> None:
    world = World(tmp_path)
    world.put("originals/a/original.mp4", b"clip a")
    world.put("thumbnails/a/thumbnail.jpg", b"thumb a")
    world.put("processing_tmp/a/part.mp4", b"work file")

    copy = world.run()

    folder = Path(copy.path)
    assert folder == world.nas / "polaris" / "videos" / str(copy.id) / "20261206T033000Z"
    manifest = world.manifest(copy)
    assert manifest.full and manifest.chain_id == str(copy.id) and manifest.deleted == []
    assert [e.path for e in manifest.files] == ["originals/a/original.mp4", "thumbnails/a/thumbnail.jpg"]
    for item in manifest.files:
        copied = folder / "files" / item.path
        assert hashlib.sha256(copied.read_bytes()).hexdigest() == item.sha256
        assert copied.stat().st_mtime_ns == item.mtime_ns
    assert gzip.decompress((folder / "database.sql.gz").read_bytes()) == b"-- dump\n"
    [dump] = world.copies.of_kind(BackupKind.DATABASE)
    assert (dump.status, dump.paired_id, copy.paired_id) == (BackupStatus.COMPLETED, copy.id, dump.id)
    assert manifest.database.sha256 == dump.checksum
    assert copy.checksum == hashlib.sha256((folder / "manifest.json").read_bytes()).hexdigest()
    assert LOCK_NAME not in world.lock.holders


@pytest.mark.unit
def test_the_next_copy_has_only_what_is_new_or_changed_and_what_was_deleted(tmp_path) -> None:
    world = World(tmp_path)
    world.put("originals/a/original.mp4", b"clip a")
    world.put("originals/b/original.mp4", b"clip b")
    world.put("thumbnails/a/thumbnail.jpg", b"thumb a")
    full = world.run(0)
    (world.storage_root / "originals/b/original.mp4").unlink()
    world.put("thumbnails/a/thumbnail.jpg", b"new thumb", mtime=1_700_000_500)
    world.put("variants/c/low_h264.mp4", b"variant c")

    incremental = world.run(7)

    manifest = world.manifest(incremental)
    assert not manifest.full and incremental.chain_id == full.id
    assert [e.path for e in manifest.files] == ["thumbnails/a/thumbnail.jpg", "variants/c/low_h264.mp4"]
    assert manifest.deleted == ["originals/b/original.mp4"]
    assert not (Path(incremental.path) / "files" / "originals").exists()  # unchanged: not copied again


@pytest.mark.unit
def test_a_full_chain_starts_a_new_one_and_the_old_chain_goes_when_it_is_completed(tmp_path) -> None:
    world = World(tmp_path, maximum=2)
    world.put("originals/a/original.mp4", b"clip a")
    first = world.run(0)
    world.run(7)

    new_full = world.run(14)

    assert world.manifest(new_full).full and new_full.chain_id == new_full.id
    assert [c.id for c in world.videos()] == [new_full.id]
    assert [d.paired_id for d in world.copies.of_kind(BackupKind.DATABASE)] == [new_full.id]
    assert not Path(first.path).parent.exists()  # the old chain's folder
    assert Path(new_full.path).exists()


@pytest.mark.unit
def test_a_new_destination_gets_a_full_copy_and_the_chain_in_the_old_one_goes(tmp_path) -> None:
    world = World(tmp_path)
    world.put("originals/a/original.mp4", b"clip a")
    old = world.run(0)
    usb = Destination(name="USB", folder=str(world.usb), for_videos=True)
    world.destinations.destinations[world.destination.id].for_videos = False
    world.destinations.save(usb)

    moved = world.run(7)

    assert world.manifest(moved).full and moved.destination_name == "USB"
    assert not Path(old.path).exists()
    assert [c.id for c in world.videos()] == [moved.id]


@pytest.mark.unit
def test_a_failed_copy_leaves_no_folder_records_both_copies_and_the_next_one_continues_the_chain(tmp_path) -> None:
    world = World(tmp_path)
    world.put("originals/a/original.mp4", b"clip a")
    full = world.run(0)
    world.backup.tool = FakeDatabaseBackupTool(error="mysqldump terminó con el código 2")

    with pytest.raises(BackupFailedError):
        world.run(7)

    failed = world.videos()[-1]
    assert failed.status == BackupStatus.FAILED and not Path(failed.path).exists()
    assert sorted(d.status.value for d in world.copies.of_kind(BackupKind.DATABASE)) == ["completed", "failed"]
    world.backup.tool = FakeDatabaseBackupTool()
    assert world.run(8).chain_id == full.id  # still an incremental of the same chain


@pytest.mark.unit
def test_an_unreadable_manifest_starts_a_new_chain(tmp_path) -> None:
    world = World(tmp_path)
    world.put("originals/a/original.mp4", b"clip a")
    full = world.run(0)
    (Path(full.path) / "manifest.json").unlink()

    again = world.run(7)

    assert world.manifest(again).full and again.chain_id == again.id


@pytest.mark.unit
def test_a_copy_left_running_by_a_dead_worker_is_closed_and_its_folder_removed(tmp_path) -> None:
    world = World(tmp_path)
    half = world.nas / "polaris" / "videos" / "chain" / "20261205T033000Z"
    half.mkdir(parents=True)
    stale = BackupCopy(kind=BackupKind.VIDEOS, destination_id=world.destination.id, destination_name="NAS",
                       path=str(half), started_at=T0 - timedelta(days=1))
    world.copies.save(stale)
    world.backup.tool = FakeDatabaseBackupTool(error="boom")

    with pytest.raises(BackupFailedError):
        world.run()

    closed = world.copies.copies[stale.id]
    assert (closed.status, closed.error) == (BackupStatus.FAILED, INTERRUPTED) and not half.exists()


@pytest.mark.unit
def test_without_a_destination_for_videos_nothing_is_copied(tmp_path) -> None:
    world = World(tmp_path)
    world.destinations.destinations[world.destination.id].for_videos = False

    with pytest.raises(NoDestinationError):
        world.run()
    assert world.tool.dumps == 0 and world.copies.copies == {}


@pytest.mark.unit
def test_a_second_run_while_one_is_running_does_nothing(tmp_path) -> None:
    world = World(tmp_path)
    world.lock.acquire(LOCK_NAME)

    assert world.run() is None and world.tool.dumps == 0


@pytest.mark.unit
def test_a_file_deleted_while_copying_is_left_out_instead_of_failing_the_copy(tmp_path, monkeypatch) -> None:
    world = World(tmp_path)
    world.put("originals/a/original.mp4", b"clip a")
    world.put("originals/b/original.mp4", b"clip b")
    storage = world.backup.storage
    real_copy = storage.copy_file

    def copy_file(root, relative, target):
        if relative == "originals/b/original.mp4":
            (world.storage_root / relative).unlink()  # the clip is deleted between the listing and its copy
        return real_copy(root, relative, target)

    monkeypatch.setattr(storage, "copy_file", copy_file)

    copy = world.run()

    assert copy.status == BackupStatus.COMPLETED
    assert [e.path for e in world.manifest(copy).files] == ["originals/a/original.mp4"]


@pytest.mark.unit
@pytest.mark.parametrize(
    "path, removable",
    [
        ("/backups/polaris/videos/chain/20261206T033000Z", True),
        ("/backups", False),
        ("/backups/polaris", False),
        ("/backups/polaris/videos/chain", False),
        ("/backups/polaris/videos/../x/y", False),
    ],
)
def test_only_a_videos_copy_folder_is_ever_removed(path, removable) -> None:
    assert is_copy_folder(path) is removable
