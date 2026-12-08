"""The list of copies and deleting them by hand (B-080 phase C, answers of 2026-12-08)."""

from datetime import datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from app.modules.backups.application import videos
from app.modules.backups.application.copies import ManageCopies, RemoveCopies
from app.modules.backups.domain.deletion import plan_deletion, restore_command
from app.modules.backups.domain.events import CopiesDeletionRequested
from app.modules.backups.domain.model import (
    BackupBusyError,
    BackupCopy,
    BackupKind,
    BackupPermissionError,
    BackupStatus,
    CopyNotFoundError,
    CopyRunningError,
    NotLastCopyError,
)
from app.modules.backups.infrastructure.local_storage import LocalBackupStorage
from app.shared.domain.actor import Actor, Role
from tests.fakes import FakeAuditLog, FakeBackupCopyRepository, FakeDistributedLock, FakeOutbox, FakeUnitOfWork

ROOT = Actor(id=uuid4(), role=Role.SUPER_ADMIN, name="root")
ADMIN = Actor(id=uuid4(), role=Role.ADMIN, name="boss")
T0 = datetime(2026, 12, 6, 3, 30)
DESTINATION = uuid4()

COMPLETED, FAILED, RUNNING, DELETING = (
    BackupStatus.COMPLETED, BackupStatus.FAILED, BackupStatus.RUNNING, BackupStatus.DELETING
)


def dump(day: int, status=COMPLETED, folder: str = "/backups") -> BackupCopy:
    started = T0 + timedelta(days=day)
    return BackupCopy(BackupKind.DATABASE, DESTINATION, "NAS", f"{folder}/polaris/database/{started:%Y%m%dT%H%M%SZ}.sql.gz",
                      started, status=status)


def chain(*statuses, start: int = 0, folder: str = "/backups") -> list[BackupCopy]:
    """A videos chain (full copy first), each copy with its paired dump; returns videos copies then dumps."""
    copies, dumps, chain_id = [], [], None
    for day, status in enumerate(statuses, start=start):
        started = T0 + timedelta(days=7 * day)
        copy_id = uuid4()
        chain_id = chain_id or copy_id
        path = f"{folder}/polaris/videos/{chain_id}/{started:%Y%m%dT%H%M%SZ}"
        paired = BackupCopy(BackupKind.DATABASE, DESTINATION, "NAS", f"{path}/database.sql.gz", started,
                            status=COMPLETED if status != RUNNING else RUNNING, paired_id=copy_id)
        copies.append(BackupCopy(BackupKind.VIDEOS, DESTINATION, "NAS", path, started, id=copy_id, status=status,
                                 chain_id=chain_id, paired_id=paired.id))
        dumps.append(paired)
    return copies + dumps


def ids(copies) -> set[UUID]:
    return {c.id for c in copies}


@pytest.mark.unit
def test_a_database_copy_goes_alone_and_a_failed_one_needs_no_worker() -> None:
    good, broken = dump(0), dump(1, FAILED)

    deletion = plan_deletion([good, broken], [good.id, broken.id])

    assert ids(deletion.by_worker) == {good.id} and ids(deletion.at_once) == {broken.id}


@pytest.mark.unit
def test_selecting_a_full_copy_takes_its_whole_chain_with_the_dumps() -> None:
    copies = chain(COMPLETED, COMPLETED, FAILED, COMPLETED)
    full, second, failed, last = copies[:4]

    deletion = plan_deletion(copies, [full.id])

    assert ids(deletion.by_worker) == ids(copies) - {failed.id, copies[6].id}
    assert ids(deletion.at_once) == {failed.id, copies[6].id}  # the failed copy and its dump have no files
    assert ids(deletion.listed) == {full.id, second.id, failed.id, last.id}


@pytest.mark.unit
def test_only_the_last_incremental_goes_alone() -> None:
    copies = chain(COMPLETED, COMPLETED, COMPLETED, FAILED)
    _, middle, last, failed = copies[:4]

    with pytest.raises(NotLastCopyError):
        plan_deletion(copies, [middle.id])
    assert ids(plan_deletion(copies, [last.id]).by_worker) == {last.id, copies[6].id}
    assert ids(plan_deletion(copies, [middle.id, last.id]).listed) == {middle.id, last.id}
    assert ids(plan_deletion(copies, [failed.id]).at_once) == {failed.id, copies[7].id}  # a failed copy goes anytime


@pytest.mark.unit
def test_a_copy_being_made_and_its_chain_are_not_touched() -> None:
    copies = chain(COMPLETED, COMPLETED, RUNNING)
    full, middle, running = copies[:3]

    for selected in (running, full, middle):
        with pytest.raises(CopyRunningError):
            plan_deletion(copies, [selected.id])


@pytest.mark.unit
def test_a_dump_that_belongs_to_a_videos_copy_cannot_be_picked_alone() -> None:
    copies = chain(COMPLETED)

    with pytest.raises(CopyNotFoundError):
        plan_deletion(copies, [copies[1].id])
    with pytest.raises(CopyNotFoundError):
        plan_deletion(copies, [uuid4()])


@pytest.mark.unit
def test_the_restore_command_names_the_path_and_only_a_completed_copy_has_one() -> None:
    weird = dump(0, folder="/backups/my disk")

    assert restore_command(weird) == "app restore '/backups/my disk/polaris/database/20261206T033000Z.sql.gz'"
    assert restore_command(dump(1, FAILED)) == ""


@pytest.fixture
def manage():
    class World:
        copies = FakeBackupCopyRepository()
        outbox = FakeOutbox()
        audit = FakeAuditLog()
        uow = FakeUnitOfWork()

    world = World()
    world.manage = ManageCopies(world.copies, world.uow, world.audit, world.outbox)
    return world


@pytest.mark.unit
def test_the_list_is_newest_first_and_a_videos_copy_carries_its_dump(manage) -> None:
    old, videos_copies = dump(0), chain(COMPLETED, start=1)
    for copy in [old, *videos_copies]:
        manage.copies.save(copy)

    rows = manage.manage.list(ROOT)

    assert [row.copy.id for row in rows] == [videos_copies[0].id, old.id]
    assert rows[0].dump.id == videos_copies[1].id and rows[1].dump is None
    with pytest.raises(BackupPermissionError):
        manage.manage.list(ADMIN)


@pytest.mark.unit
def test_deleting_marks_the_copies_asks_the_worker_and_audits_each_listed_one(manage) -> None:
    copies = chain(COMPLETED, FAILED)
    for copy in copies:
        manage.copies.save(copy)
    full, failed = copies[:2]

    assert manage.manage.delete(ROOT, [full.id]) == 2

    assert set(manage.copies.copies) == {full.id, copies[2].id}  # the failed copy's rows went at once
    assert {c.status for c in manage.copies.copies.values()} == {DELETING}
    assert manage.outbox.messages == [CopiesDeletionRequested(copy_ids=[full.id, copies[2].id])]
    assert [(e.action, e.entity_id) for e in manage.audit.entries] == [
        ("backups.copy.delete", str(full.id)), ("backups.copy.delete", str(failed.id))
    ]
    assert manage.uow.commits == 1
    with pytest.raises(BackupPermissionError):
        manage.manage.delete(ADMIN, [full.id])


@pytest.mark.unit
def test_deleting_only_failed_copies_needs_no_worker(manage) -> None:
    broken = dump(0, FAILED)
    manage.copies.save(broken)

    manage.manage.delete(ROOT, [broken.id])

    assert manage.copies.copies == {} and manage.outbox.messages == []


class Disk:
    """Real folders for the worker's side."""

    def __init__(self, tmp_path: Path) -> None:
        self.root = tmp_path / "backups"
        self.copies = FakeBackupCopyRepository()
        self.lock = FakeDistributedLock()
        self.storage = LocalBackupStorage()
        self.remove = RemoveCopies(self.copies, self.storage, FakeUnitOfWork(), self.lock)

    def add(self, *copies: BackupCopy, status=DELETING) -> None:
        for copy in copies:
            path = Path(copy.path)
            if copy.kind == BackupKind.VIDEOS:
                (path / "files").mkdir(parents=True, exist_ok=True)
                (path / "manifest.json").write_text("{}")
            elif copy.paired_id is None:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"dump")
            copy.status = status
            self.copies.save(copy)


@pytest.mark.unit
def test_the_worker_removes_the_files_then_the_rows(tmp_path) -> None:
    disk = Disk(tmp_path)
    alone = dump(0, folder=str(disk.root))
    videos_copies = chain(COMPLETED, COMPLETED, folder=str(disk.root))
    disk.add(alone, *videos_copies)

    disk.remove.execute([c.id for c in [alone, *videos_copies]])

    assert disk.copies.copies == {}
    assert not Path(alone.path).exists()
    assert not (disk.root / "polaris" / "videos" / str(videos_copies[0].id)).exists()  # the chain folder too
    assert (disk.root / "polaris" / "videos").exists()
    assert disk.lock.holders == {}


@pytest.mark.unit
def test_an_unmounted_destination_leaves_the_rows_with_the_error(tmp_path) -> None:
    disk = Disk(tmp_path)
    gone = dump(0, DELETING, folder=str(tmp_path / "usb"))  # nothing there: the disk is not mounted
    disk.copies.save(gone)

    disk.remove.execute([gone.id])

    kept = disk.copies.copies[gone.id]
    assert kept.status == DELETING and "montado" in kept.error


@pytest.mark.unit
def test_a_folder_already_gone_in_a_mounted_destination_counts_as_removed(tmp_path) -> None:
    disk = Disk(tmp_path)
    copies = chain(COMPLETED, folder=str(disk.root))
    disk.add(*copies)
    for item in Path(copies[0].path).iterdir():
        item.rmdir() if item.is_dir() else item.unlink()
    Path(copies[0].path).rmdir()

    disk.remove.execute([c.id for c in copies])

    assert disk.copies.copies == {}


@pytest.mark.unit
def test_when_a_videos_copy_cannot_be_removed_it_and_the_older_ones_stay(tmp_path, monkeypatch) -> None:
    disk = Disk(tmp_path)
    copies = chain(COMPLETED, COMPLETED, COMPLETED, folder=str(disk.root))
    disk.add(*copies)
    full, middle, last = copies[:3]
    real = disk.storage.remove_folder
    monkeypatch.setattr(disk.storage, "remove_folder", lambda path: None if path == middle.path else real(path))

    disk.remove.execute([c.id for c in copies])

    assert set(disk.copies.copies) == {full.id, middle.id, copies[3].id, copies[4].id}
    assert all("No se pudo borrar" in c.error for c in disk.copies.copies.values())
    assert not Path(last.path).exists() and Path(full.path).exists()


@pytest.mark.unit
def test_a_path_that_is_not_a_copy_is_never_removed(tmp_path) -> None:
    disk = Disk(tmp_path)
    odd = BackupCopy(BackupKind.VIDEOS, DESTINATION, "NAS", str(disk.root), T0, status=DELETING)
    disk.root.mkdir()
    disk.copies.save(odd)

    disk.remove.execute([odd.id])

    assert disk.root.exists() and "no tiene la forma" in disk.copies.copies[odd.id].error
    short = BackupCopy(BackupKind.VIDEOS, DESTINATION, "NAS", "/", T0, status=DELETING)
    disk.copies.save(short)
    disk.remove.execute([short.id])
    assert "no tiene la forma" in disk.copies.copies[short.id].error


@pytest.mark.unit
def test_while_a_copy_of_that_kind_is_being_made_the_deletion_waits(tmp_path) -> None:
    disk = Disk(tmp_path)
    copies = chain(COMPLETED, folder=str(disk.root))
    disk.add(*copies)
    disk.lock.acquire(videos.LOCK_NAME)

    with pytest.raises(BackupBusyError):
        disk.remove.execute([c.id for c in copies])
    assert Path(copies[0].path).exists()


@pytest.mark.unit
def test_copies_no_longer_marked_are_left_alone(tmp_path) -> None:
    disk = Disk(tmp_path)
    copy = dump(0, folder=str(disk.root))
    disk.add(copy, status=COMPLETED)

    disk.remove.execute([copy.id])

    assert Path(copy.path).exists() and copy.id in disk.copies.copies
