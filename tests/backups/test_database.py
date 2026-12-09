"""The database copy (B-080, decision 38): the file, the record, the maximum and the failures."""

import gzip
import hashlib
from pathlib import Path
from datetime import datetime, timedelta
from uuid import uuid4

import pytest

from app.modules.backups.application.database import (
    INTERRUPTED,
    LOCK_NAME,
    BackupDatabase,
    BackupFailedError,
    DatabaseBackupPolicy,
)
from app.modules.backups.domain.model import (
    BackupCopy,
    BackupKind,
    BackupStatus,
    Destination,
    NoDestinationError,
    copies_to_prune,
)
from app.modules.backups.infrastructure.local_storage import LocalBackupStorage
from tests.fakes import (
    FakeBackupCopyRepository,
    FakeDatabaseBackupTool,
    FakeDestinationRepository,
    FakeDistributedLock,
    FakeUnitOfWork,
)

T0 = datetime(2026, 12, 1, 3, 30)


def copy(days: int, status=BackupStatus.COMPLETED, paired=False) -> BackupCopy:
    return BackupCopy(
        kind=BackupKind.DATABASE, destination_id=uuid4(), destination_name="NAS", path=f"/b/{days}.sql.gz",
        started_at=T0 + timedelta(days=days), status=status, paired_id=uuid4() if paired else None,
    )


@pytest.mark.unit
def test_past_the_maximum_the_oldest_completed_copies_go_with_older_failed_ones() -> None:
    old_failed, oldest, middle, newer_failed, newest = (
        copy(0, BackupStatus.FAILED), copy(1), copy(2), copy(3, BackupStatus.FAILED), copy(4),
    )
    paired, running = copy(-5, paired=True), copy(-6, BackupStatus.RUNNING)

    doomed = copies_to_prune([old_failed, oldest, middle, newer_failed, newest, paired, running], maximum=2)

    # Kept: newest and middle; the failed copy after middle stays so its error can be seen.
    assert {c.path for c in doomed} == {old_failed.path, oldest.path}


@pytest.mark.unit
def test_without_completed_copies_nothing_is_pruned() -> None:
    assert copies_to_prune([copy(0, BackupStatus.FAILED), copy(1, BackupStatus.FAILED)], maximum=1) == []


class World:
    def __init__(self, tmp_path, tool=None, maximum=2) -> None:
        self.folder = tmp_path / "nas"
        self.folder.mkdir()
        self.destination = Destination(name="NAS", folder=str(self.folder), for_database=True)
        self.destinations = FakeDestinationRepository([self.destination])
        self.copies = FakeBackupCopyRepository()
        self.tool = tool or FakeDatabaseBackupTool()
        self.lock = FakeDistributedLock()
        self.clock = [T0]
        self.backup = BackupDatabase(
            self.destinations, self.copies, self.tool, LocalBackupStorage(), FakeUnitOfWork(), self.lock,
            lambda: DatabaseBackupPolicy(instance_name="polaris", maximum=maximum), lambda: self.clock[0],
        )

    def run(self, days: int = 0):
        self.clock[0] = T0 + timedelta(days=days)
        return self.backup.execute()


@pytest.mark.unit
def test_a_copy_is_written_under_the_instance_folder_and_recorded_with_its_checksum(tmp_path) -> None:
    world = World(tmp_path)

    done = world.run()

    expected = world.folder / "polaris" / "database" / "20261201T033000Z.sql.gz"
    assert done.path == str(expected) and gzip.decompress(expected.read_bytes()) == b"-- dump\n"
    [stored] = world.copies.of_kind(BackupKind.DATABASE)
    assert (stored.status, stored.destination_name, stored.size_bytes) == (
        BackupStatus.COMPLETED, "NAS", expected.stat().st_size,
    )
    assert stored.checksum == hashlib.sha256(expected.read_bytes()).hexdigest()
    assert LOCK_NAME not in world.lock.holders  # released


@pytest.mark.unit
def test_past_the_maximum_old_copies_lose_their_row_and_their_file(tmp_path) -> None:
    world = World(tmp_path, maximum=2)
    first = world.run(0)

    world.run(1)
    world.run(2)

    assert [c.started_at.day for c in world.copies.of_kind(BackupKind.DATABASE)] == [2, 3]
    assert not (tmp_path / first.path).exists()
    assert len(list((world.folder / "polaris" / "database").iterdir())) == 2


@pytest.mark.unit
def test_the_copy_made_before_a_restore_deletes_no_old_copy(tmp_path) -> None:
    world = World(tmp_path, maximum=2)
    first = world.run(0)
    world.run(1)

    world.clock[0] = T0 + timedelta(days=2)
    world.backup.execute(prune=False)

    assert len(world.copies.of_kind(BackupKind.DATABASE)) == 3
    assert Path(first.path).exists()


@pytest.mark.unit
def test_a_failed_dump_leaves_no_half_file_and_is_recorded(tmp_path) -> None:
    world = World(tmp_path, tool=FakeDatabaseBackupTool(error="mysqldump terminó con el código 2"))

    with pytest.raises(BackupFailedError):
        world.run()

    [failed] = world.copies.of_kind(BackupKind.DATABASE)
    assert (failed.status, failed.error) == (BackupStatus.FAILED, "mysqldump terminó con el código 2")
    assert failed.finished_at is not None
    assert list((world.folder / "polaris" / "database").iterdir()) == []


@pytest.mark.unit
def test_a_missing_folder_is_a_failed_copy(tmp_path) -> None:
    world = World(tmp_path)
    world.folder.rmdir()

    with pytest.raises(BackupFailedError, match="no existe en el worker"):
        world.run()
    assert world.copies.of_kind(BackupKind.DATABASE)[0].status == BackupStatus.FAILED


@pytest.mark.unit
def test_without_a_destination_for_the_database_nothing_is_dumped(tmp_path) -> None:
    world = World(tmp_path)
    world.destinations.destinations[world.destination.id].for_database = False

    with pytest.raises(NoDestinationError):
        world.run()
    assert world.tool.dumps == 0 and world.copies.copies == {}


@pytest.mark.unit
def test_a_second_run_while_one_is_running_does_nothing(tmp_path) -> None:
    world = World(tmp_path)
    world.lock.acquire(LOCK_NAME)

    assert world.run() is None
    assert world.tool.dumps == 0


@pytest.mark.unit
def test_a_copy_left_running_by_a_dead_worker_is_closed_and_its_half_file_removed(tmp_path) -> None:
    world = World(tmp_path)
    half = world.folder / "polaris" / "database" / "20261130T033000Z.sql.gz"
    half.parent.mkdir(parents=True)
    half.write_bytes(b"half")
    stale = BackupCopy(
        kind=BackupKind.DATABASE, destination_id=world.destination.id, destination_name="NAS", path=str(half),
        started_at=T0 - timedelta(days=1),
    )
    world.copies.save(stale)
    world.tool = FakeDatabaseBackupTool(error="mysqldump terminó con el código 2")
    world.backup.tool = world.tool

    with pytest.raises(BackupFailedError):
        world.run()  # fails, so nothing is pruned and the closed copy can be seen

    closed = world.copies.copies[stale.id]
    assert (closed.status, closed.error) == (BackupStatus.FAILED, INTERRUPTED)
    assert not half.exists()

    world.backup.tool = FakeDatabaseBackupTool()
    world.run(1)
    assert stale.id not in world.copies.copies  # older than the kept copy: pruned


@pytest.mark.unit
def test_two_runs_in_the_same_second_never_overwrite_or_remove_the_first_file(tmp_path) -> None:
    world = World(tmp_path)
    first = world.run()

    with pytest.raises(BackupFailedError, match="Ya existe"):
        world.run()  # same clock: same name

    assert gzip.decompress(open(first.path, "rb").read()) == b"-- dump\n"
    statuses = sorted(c.status.value for c in world.copies.of_kind(BackupKind.DATABASE))
    assert statuses == ["completed", "failed"]
