"""Backup destinations (B-080, decision 38a): rules, marks per kind, audit and the worker's check."""

from datetime import datetime
from uuid import uuid4

import pytest

from app.modules.backups.application.destinations import CheckDestinationFolder, ManageDestinations
from app.modules.backups.domain.events import DestinationSaved
from app.modules.backups.domain.model import (
    BackupKind,
    BackupPermissionError,
    Destination,
    DestinationInUseError,
    InvalidDestinationError,
)
from app.modules.backups.infrastructure.local_storage import LocalBackupStorage
from app.shared.domain.actor import Actor, Role
from tests.fakes import FakeAuditLog, FakeDestinationRepository, FakeOutbox, FakeUnitOfWork

ROOT = Actor(id=uuid4(), role=Role.SUPER_ADMIN, name="root")
ADMIN = Actor(id=uuid4(), role=Role.ADMIN, name="boss")
NOW = datetime(2026, 12, 1, 3, 30)


@pytest.fixture
def world():
    class World:
        destinations = FakeDestinationRepository()
        outbox = FakeOutbox()
        audit = FakeAuditLog()
        uow = FakeUnitOfWork()

    world = World()
    world.manage = ManageDestinations(world.destinations, world.uow, world.audit, world.outbox)
    return world


@pytest.mark.unit
def test_a_new_destination_is_saved_audited_and_sent_to_the_worker_to_check(world) -> None:
    saved = world.manage.save(ROOT, " NAS ", "/backups/nas/", True, False)

    assert (saved.name, saved.folder, saved.for_database, saved.for_videos) == ("NAS", "/backups/nas", True, False)
    assert world.outbox.messages == [DestinationSaved(destination_id=saved.id)]
    assert [entry.action for entry in world.audit.entries] == ["backups.destination.save"]
    assert world.uow.commits == 1


@pytest.mark.unit
def test_marking_a_destination_for_a_kind_takes_the_mark_from_the_other(world) -> None:
    old = world.manage.save(ROOT, "Viejo", "/backups/old", True, True)

    new = world.manage.save(ROOT, "Nuevo", "/backups/new", True, False)

    assert world.destinations.for_kind(BackupKind.DATABASE).id == new.id
    assert world.destinations.for_kind(BackupKind.VIDEOS).id == old.id  # untouched


@pytest.mark.unit
def test_only_a_new_folder_is_checked_again(world) -> None:
    saved = world.manage.save(ROOT, "NAS", "/backups/nas", False, False)
    world.destinations.destinations[saved.id].checked_at = NOW

    world.manage.save(ROOT, "NAS 2", "/backups/nas", True, False, saved.id)
    assert len(world.outbox.messages) == 1 and world.destinations.get(saved.id).checked_at == NOW

    world.manage.save(ROOT, "NAS 2", "/backups/other", True, False, saved.id)
    assert len(world.outbox.messages) == 2 and world.destinations.get(saved.id).checked_at is None


@pytest.mark.unit
@pytest.mark.parametrize(
    "name, folder",
    [("", "/backups"), ("NAS", "backups"), ("NAS", "")],
)
def test_a_destination_needs_a_name_and_an_absolute_folder(world, name, folder) -> None:
    with pytest.raises(InvalidDestinationError):
        world.manage.save(ROOT, name, folder, False, False)


@pytest.mark.unit
def test_two_destinations_cannot_share_a_name(world) -> None:
    world.manage.save(ROOT, "NAS", "/backups/a", False, False)

    with pytest.raises(InvalidDestinationError, match="already exists"):
        world.manage.save(ROOT, "NAS", "/backups/b", False, False)


@pytest.mark.unit
def test_only_a_super_admin_manages_destinations(world) -> None:
    with pytest.raises(BackupPermissionError):
        world.manage.save(ADMIN, "NAS", "/backups", False, False)
    with pytest.raises(BackupPermissionError):
        world.manage.list(ADMIN)


@pytest.mark.unit
def test_a_destination_in_use_cannot_be_deleted(world) -> None:
    used = world.manage.save(ROOT, "NAS", "/backups/a", False, True)
    free = world.manage.save(ROOT, "Libre", "/backups/b", False, False)

    with pytest.raises(DestinationInUseError):
        world.manage.delete(ROOT, used.id)
    world.manage.delete(ROOT, free.id)

    assert [d.name for d in world.manage.list(ROOT)] == ["NAS"]
    assert world.audit.entries[-1].action == "backups.destination.delete"


@pytest.mark.unit
def test_the_worker_check_keeps_the_result(tmp_path) -> None:
    good = Destination(name="ok", folder=str(tmp_path))
    missing = Destination(name="ko", folder=str(tmp_path / "not-mounted"))
    destinations = FakeDestinationRepository([good, missing])
    check = CheckDestinationFolder(destinations, LocalBackupStorage(), FakeUnitOfWork(), lambda: NOW)

    check.execute(good.id)
    check.execute(missing.id)

    assert (destinations.get(good.id).checked_at, destinations.get(good.id).check_error) == (NOW, None)
    assert "no existe en el worker" in destinations.get(missing.id).check_error
    assert list(tmp_path.iterdir()) == []  # the probe file is gone
    assert check.execute(uuid4()) is None  # deleted meanwhile
