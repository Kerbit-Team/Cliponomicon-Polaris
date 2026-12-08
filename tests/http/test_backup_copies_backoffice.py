"""Backoffice screen «Copias de seguridad» (B-080 phase C), driven with Mateu's test client."""

from contextlib import contextmanager
from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from mateu_ui.core.action_guard import MateuForbiddenException
from mateu_ui.testing import MateuTest
from mateu_ui.uidl import Identity

from app.modules.backups.application.copies import ManageCopies
from app.modules.backups.domain.events import CopiesDeletionRequested
from app.modules.backups.domain.model import BackupCopy, BackupKind, BackupStatus
from app.modules.backups.entrypoints import backoffice as backups_backoffice
from tests.fakes import FakeAuditLog, FakeBackupCopyRepository, FakeOutbox, FakeUnitOfWork

T0 = datetime(2026, 12, 6, 3, 30)
NAS = uuid4()


def videos_copy(day: int, chain_id=None, status=BackupStatus.COMPLETED) -> tuple[BackupCopy, BackupCopy]:
    started = T0 + timedelta(days=day)
    copy_id = uuid4()
    chain_id = chain_id or copy_id
    path = f"/backups/polaris/videos/{chain_id}/{started:%Y%m%dT%H%M%SZ}"
    dump = BackupCopy(BackupKind.DATABASE, NAS, "NAS", f"{path}/database.sql.gz", started, paired_id=copy_id,
                      status=BackupStatus.COMPLETED, size_bytes=1000)
    copy = BackupCopy(BackupKind.VIDEOS, NAS, "NAS", path, started, id=copy_id, chain_id=chain_id, paired_id=dump.id,
                      status=status, size_bytes=5 * 1024**3)
    return copy, dump


@pytest.fixture
def screens(monkeypatch):
    database = BackupCopy(BackupKind.DATABASE, NAS, "NAS", "/backups/polaris/database/20261205T033000Z.sql.gz",
                          T0 - timedelta(days=1), status=BackupStatus.COMPLETED, size_bytes=2_500_000)
    broken = BackupCopy(BackupKind.DATABASE, NAS, "NAS", "/backups/polaris/database/20261204T033000Z.sql.gz",
                        T0 - timedelta(days=2), status=BackupStatus.FAILED, error="mysqldump terminó con el código 2")
    full, full_dump = videos_copy(0)
    incremental, incremental_dump = videos_copy(7, chain_id=full.id)
    copies = FakeBackupCopyRepository([database, broken, full, full_dump, incremental, incremental_dump])
    outbox, audit = FakeOutbox(), FakeAuditLog()

    @contextmanager
    def services():
        yield SimpleNamespace(copies=ManageCopies(copies, FakeUnitOfWork(), audit, outbox))

    monkeypatch.setattr(backups_backoffice, "_open_backup_services", services)
    monkeypatch.setattr(backups_backoffice, "_clock", lambda: "Europe/Madrid")
    mateu = MateuTest(backups_backoffice)

    def open_as(role: str):
        identity = Identity(roles=(role,), name=role, claims={"sub": str(uuid4())})
        return mateu.open("/backup-copies", identity)

    return SimpleNamespace(open_as=open_as, copies=copies, outbox=outbox, audit=audit, database=database,
                           broken=broken, full=full, incremental=incremental)


def press(screen, label: str):
    return next(button for button in screen.buttons if button.label == label).press()


def row_with(screen, copy: BackupCopy):
    return next(row for row in screen.listing().rows if row["id"] == str(copy.id))


@pytest.mark.http
@pytest.mark.parametrize("role", ["admin", "user"])
def test_only_a_super_admin_opens_the_screen(screens, role) -> None:
    with pytest.raises(MateuForbiddenException):
        screens.open_as(role)


@pytest.mark.http
def test_the_list_shows_each_copy_newest_first_with_how_to_restore_it(screens) -> None:
    listing = screens.open_as("super_admin").listing()

    assert listing.column_labels == [
        "Id", "Fecha", "Tipo", "Destino", "Tamaño", "Estado", "Su base", "Cadena", "Para restaurar (en el worker)"
    ]
    rows = [{k: v for k, v in row.values.items() if k not in ("id", "_rowNumber")} for row in listing.rows]
    chain = str(screens.full.id)[:8]
    assert rows == [
        {"started": "2026-12-13 04:30", "kind": "Vídeos, incremental", "destination": "NAS", "size": "5,0 GB",
         "status": "Completada", "dump": "Completada", "chain": chain,
         "restore": f"app restore {screens.incremental.path}"},
        {"started": "2026-12-06 04:30", "kind": "Vídeos, completa", "destination": "NAS", "size": "5,0 GB",
         "status": "Completada", "dump": "Completada", "chain": chain, "restore": f"app restore {screens.full.path}"},
        {"started": "2026-12-05 04:30", "kind": "Base", "destination": "NAS", "size": "2,4 MB",
         "status": "Completada", "dump": "", "chain": "", "restore": f"app restore {screens.database.path}"},
        {"started": "2026-12-04 04:30", "kind": "Base", "destination": "NAS", "size": "",
         "status": "Fallida: mysqldump terminó con el código 2", "dump": "", "chain": "", "restore": ""},
    ]  # the dumps of the videos copies are not rows of their own


@pytest.mark.http
def test_deleting_a_full_copy_marks_its_whole_chain_and_asks_the_worker(screens) -> None:
    screen = screens.open_as("super_admin")
    row_with(screen, screens.full).select()

    press(screen, "Delete")

    marked = [c for c in screens.copies.copies.values() if c.status == BackupStatus.DELETING]
    assert len(marked) == 4  # both videos copies and their dumps
    [message] = screens.outbox.messages
    assert isinstance(message, CopiesDeletionRequested) and len(message.copy_ids) == 4
    assert [entry.action for entry in screens.audit.entries] == ["backups.copy.delete"] * 2
    statuses = {row["kind"]: row["status"] for row in screens.open_as("super_admin").listing().rows}
    assert statuses["Vídeos, completa"] == "Borrando"


@pytest.mark.http
def test_a_failed_copy_goes_at_once(screens) -> None:
    screen = screens.open_as("super_admin")
    row_with(screen, screens.broken).select()

    press(screen, "Delete")

    assert screens.broken.id not in screens.copies.copies and screens.outbox.messages == []


@pytest.mark.http
def test_an_incremental_with_a_newer_copy_is_refused_in_spanish(screens) -> None:
    newer, newer_dump = videos_copy(14, chain_id=screens.full.id)
    screens.copies.save(newer)
    screens.copies.save(newer_dump)
    screen = screens.open_as("super_admin")
    row_with(screen, screens.incremental).select()

    result = press(screen, "Delete")

    assert result.last_message.text.startswith("De una cadena de vídeos solo se puede borrar la última copia")
    assert screens.copies.copies[screens.incremental.id].status == BackupStatus.COMPLETED
