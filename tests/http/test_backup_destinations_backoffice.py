"""Backoffice screen «Destinos de copias» (B-080), driven with Mateu's test client."""

from contextlib import contextmanager
from datetime import datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from mateu_ui.core.action_guard import MateuForbiddenException
from mateu_ui.testing import MateuTest
from mateu_ui.uidl import Identity

from app.modules.backups.application.destinations import ManageDestinations
from app.modules.backups.domain.events import DestinationSaved
from app.modules.backups.domain.model import Destination
from app.modules.backups.entrypoints import backoffice as backups_backoffice
from tests.fakes import FakeAuditLog, FakeDestinationRepository, FakeOutbox, FakeUnitOfWork


@pytest.fixture
def screens(monkeypatch):
    nas = Destination(
        name="NAS", folder="/backups/nas", for_database=True, checked_at=datetime(2026, 12, 1, 3, 0), check_error=None
    )
    broken = Destination(name="Disco", folder="/backups/disk", checked_at=datetime(2026, 12, 1, 3, 0),
                         check_error="No se puede escribir en /backups/disk: Permission denied")
    destinations = FakeDestinationRepository([nas, broken])
    outbox, audit = FakeOutbox(), FakeAuditLog()

    @contextmanager
    def services():
        yield SimpleNamespace(destinations=ManageDestinations(destinations, FakeUnitOfWork(), audit, outbox))

    monkeypatch.setattr(backups_backoffice, "_open_backup_services", services)
    monkeypatch.setattr(backups_backoffice, "_clock", lambda: "Europe/Madrid")
    mateu = MateuTest(backups_backoffice)

    def open_as(role: str):
        identity = Identity(roles=(role,), name=role, claims={"sub": str(uuid4())})
        return mateu.open("/backup-destinations", identity)

    return SimpleNamespace(open_as=open_as, destinations=destinations, outbox=outbox, audit=audit, nas=nas)


def press(screen, label: str):
    return next(button for button in screen.buttons if button.label == label).press()


def row_of(screen, name: str):
    return next(row for row in screen.listing().rows if row["name"] == name)


@pytest.mark.http
@pytest.mark.parametrize("role", ["admin", "user"])
def test_only_a_super_admin_opens_the_screen(screens, role) -> None:
    with pytest.raises(MateuForbiddenException):
        screens.open_as(role)


@pytest.mark.http
def test_the_listing_shows_each_destination_with_its_check(screens) -> None:
    listing = screens.open_as("super_admin").listing()

    assert listing.column_labels == ["Nombre", "Carpeta", "Para la base", "Para vídeos", "Comprobación"]
    checks = {row["name"]: row["check"] for row in listing.rows}
    assert checks == {
        "NAS": "Comprobado 2026-12-01 04:00",  # on the instance clock
        "Disco": "Error: No se puede escribir en /backups/disk: Permission denied",
    }


@pytest.mark.http
def test_a_new_destination_is_saved_and_sent_to_the_worker(screens) -> None:
    form = press(screens.open_as("super_admin"), "New")
    form.field("name").set("USB")
    form.field("folder").set("/backups/usb")
    form.field("forDatabase").set(True)

    press(form, "Save")

    usb = screens.destinations.get_by_name("USB")
    assert usb is not None and usb.for_database
    assert screens.destinations.get(screens.nas.id).for_database is False  # the mark moved
    assert screens.outbox.messages == [DestinationSaved(destination_id=usb.id)]
    assert [entry.action for entry in screens.audit.entries] == ["backups.destination.save"]


@pytest.mark.http
def test_a_relative_folder_is_refused_in_spanish(screens) -> None:
    form = press(screens.open_as("super_admin"), "New")
    form.field("name").set("USB")
    form.field("folder").set("backups/usb")

    result = press(form, "Save")

    assert result.last_message.text == "La carpeta tiene que ser una ruta absoluta, que empiece por «/»."


@pytest.mark.http
def test_a_destination_in_use_is_not_deleted(screens) -> None:
    screen = screens.open_as("super_admin")
    row_of(screen, "NAS").select()

    result = press(screen, "Delete")

    assert result.last_message.text == "Ese destino se usa para la base o para los vídeos: quita antes esa marca."
    assert screens.destinations.get(screens.nas.id) is not None
