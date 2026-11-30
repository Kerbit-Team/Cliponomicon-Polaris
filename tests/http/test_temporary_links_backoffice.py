"""Backoffice «Enlaces temporales» (B-069, phase C)."""

from contextlib import contextmanager
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from mateu_ui.core.action_guard import MateuForbiddenException
from mateu_ui.testing import MateuTest
from mateu_ui.uidl import Identity

from app.modules.access.application.links import LinkLimits, LinksConsole, ManageLinks
from app.modules.access.domain.links import LinkAudience, TemporaryLink
from app.modules.access.entrypoints import backoffice as access_backoffice
from app.modules.access.public import Action
from tests.factories import make_video
from tests.fakes import FakeAuditLog, FakeClock, FakeRuleTargets, FakeTemporaryLinkRepository, FakeUnitOfWork, FakeVideoRepository

NOW = FakeClock().now


def _link(clip_id, created_by, minutes, **changes) -> TemporaryLink:
    values = dict(
        clip_id=clip_id, code_hash=uuid4().hex, code_prefix="abc123", audience=LinkAudience.ANYONE,
        actions=frozenset({Action.VIEW, Action.DOWNLOAD}), expires_at=NOW + timedelta(days=1),
        created_by=created_by, created_at=NOW + timedelta(minutes=minutes),
    )
    return TemporaryLink(**(values | changes))


@pytest.fixture
def screens(monkeypatch):
    ana = uuid4()
    clip = make_video(title="Remontada", owner_id=ana)
    targets = FakeRuleTargets(FakeVideoRepository([clip]), users={ana: "ana"})
    links, audit = FakeTemporaryLinkRepository(), FakeAuditLog()
    active = links.add(_link(clip.id, ana, 2))
    links.add(_link(clip.id, ana, 1, revoked_at=NOW))
    links.add(_link(uuid4(), ana, 0, expires_at=NOW - timedelta(hours=1)))  # its clip is gone

    @contextmanager
    def console():
        manage = ManageLinks(links, FakeUnitOfWork(), audit, FakeClock(), lambda: LinkLimits(7, 30))
        yield LinksConsole(links, manage, targets, FakeClock())

    monkeypatch.setattr(access_backoffice, "_open_links_console", console)
    mateu = MateuTest(access_backoffice)

    def open_as(role: str):
        return mateu.open("/temporary-links", Identity(roles=(role,), name=role, claims={"sub": str(uuid4())}))

    return SimpleNamespace(open_as=open_as, links=links, audit=audit, active=active)


def rows(screen) -> list[tuple]:
    return [(row["clip"], row["creator"], row["status"]) for row in screen.listing().rows]


def press(screen, label: str):
    return next(button for button in screen.buttons if button.label == label).press()


@pytest.mark.http
def test_only_admins_open_it(screens) -> None:
    with pytest.raises(MateuForbiddenException):
        screens.open_as("user")
    assert screens.open_as("admin") is not None


@pytest.mark.http
def test_every_link_newest_first_with_names_and_state(screens) -> None:
    screen = screens.open_as("admin")

    assert rows(screen) == [
        ("Remontada", "ana", "Activo"),
        ("Remontada", "ana", "Revocado"),
        ("(vídeo borrado)", "ana", "Caducado"),
    ]
    first = screen.listing().rows[0]
    assert (first["code"], first["actions"], first["audience"], first["uses"]) == (
        "abc123…", "Ver, Descargar", "Cualquiera con el enlace", 0
    )


@pytest.mark.http
def test_filter_by_state_and_search(screens) -> None:
    assert rows(screens.open_as("admin").listing().filter("status", "REVOKED")) == [("Remontada", "ana", "Revocado")]
    assert len(rows(screens.open_as("admin").listing().search("borrado"))) == 1


@pytest.mark.http
def test_an_admin_revokes_a_link_and_it_is_audited(screens) -> None:
    screen = screens.open_as("admin")
    next(row for row in screen.listing().rows if row["status"] == "Activo").select()

    result = press(screen, "Revocar")

    assert result.last_message.text == "Enlaces revocados: 1."
    assert screens.links.get(screens.active.id).revoked_at is not None
    assert [entry.action for entry in screens.audit.entries] == ["access.link.revoke"]


@pytest.mark.http
def test_menu_has_the_links_screen(quiet_status_panel) -> None:
    from app.bootstrap.backoffice import status as status_backoffice
    from app.bootstrap.backoffice.shell import build_shell

    shell = MateuTest(build_shell([]), status_backoffice, access_backoffice).open(
        "/", Identity(roles=("admin",), name="boss", claims={"sub": "00000000-0000-0000-0000-000000000001"})
    )

    assert "Contenido > Enlaces temporales" in shell.menu
