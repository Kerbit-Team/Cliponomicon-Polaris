"""Backups in SQL (B-080): destinations and the record of copies round trip."""

from datetime import datetime, timedelta
from uuid import uuid4

import pytest

from app.modules.backups.domain.model import BackupCopy, BackupKind, BackupStatus, Destination
from app.modules.backups.infrastructure.repository import (
    SqlAlchemyBackupCopyRepository,
    SqlAlchemyDestinationRepository,
)

T0 = datetime(2026, 12, 1, 3, 30, 0, 123456)


@pytest.mark.db
def test_destinations_round_trip_and_are_found_by_kind_and_name(session) -> None:
    repository = SqlAlchemyDestinationRepository(session)
    nas = Destination(name="NAS", folder="/backups/nas", for_database=True, checked_at=T0, check_error=None)
    disk = Destination(name="Disco", folder="/backups/disk", for_videos=True, check_error="sin permiso")
    repository.save(nas)
    repository.save(disk)
    session.commit()

    assert repository.get(nas.id) == nas
    assert repository.for_kind(BackupKind.DATABASE).id == nas.id
    assert repository.for_kind(BackupKind.VIDEOS).id == disk.id
    assert repository.get_by_name("Disco").check_error == "sin permiso"

    nas.for_database = False
    repository.save(nas)
    repository.remove(disk.id)
    session.commit()
    assert repository.for_kind(BackupKind.DATABASE) is None
    assert [d.name for d in repository.list()] == ["NAS"]


@pytest.mark.db
def test_copies_round_trip_in_start_order(session) -> None:
    repository = SqlAlchemyBackupCopyRepository(session)
    later = BackupCopy(
        kind=BackupKind.DATABASE, destination_id=uuid4(), destination_name="NAS", path="/b/2.sql.gz",
        started_at=T0 + timedelta(days=1), status=BackupStatus.COMPLETED, finished_at=T0 + timedelta(days=1),
        size_bytes=5_000_000_000, checksum="a" * 64, paired_id=uuid4(), chain_id=uuid4(),
    )
    earlier = BackupCopy(
        kind=BackupKind.DATABASE, destination_id=uuid4(), destination_name="NAS", path="/b/1.sql.gz",
        started_at=T0, status=BackupStatus.FAILED, error="mysqldump terminó con el código 2",
    )
    repository.save(later)
    repository.save(earlier)
    session.commit()

    assert repository.of_kind(BackupKind.DATABASE) == [earlier, later]
    assert repository.of_kind(BackupKind.VIDEOS) == []
    repository.remove(earlier.id)
    session.commit()
    assert repository.of_kind(BackupKind.DATABASE) == [later]


@pytest.mark.db
def test_a_copy_being_deleted_keeps_its_status_and_error(session) -> None:
    repository = SqlAlchemyBackupCopyRepository(session)
    copy = BackupCopy(BackupKind.DATABASE, uuid4(), "NAS", "/backups/polaris/database/x.sql.gz", T0,
                      status=BackupStatus.DELETING, error="No se encuentra /backups/polaris/database")
    repository.save(copy)
    session.commit()

    [found] = repository.of_kind(BackupKind.DATABASE)
    assert (found.status, found.error) == (BackupStatus.DELETING, copy.error)
