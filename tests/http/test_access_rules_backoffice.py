"""Backoffice «Reglas de acceso» (B-068, phase C)."""

from contextlib import contextmanager
from types import SimpleNamespace
from uuid import uuid4

import pytest
from mateu_ui.testing import MateuTest
from mateu_ui.uidl import Identity

from app.modules.access.entrypoints import backoffice as access_backoffice
from app.modules.access.public import ANONYMOUS, INSTANCE, REGISTERED, AccessRule, Action, Effect, Scope, Subject
from tests.factories import make_video
from tests.fakes import FakeAccessRuleRepository, FakeAuditLog, FakeRuleTargets, FakeVideoRepository, rules_console


@pytest.fixture
def screens(monkeypatch):
    ana, terror, clip = uuid4(), uuid4(), make_video(title="Remontada")
    targets = FakeRuleTargets(FakeVideoRepository([clip]), users={ana: "ana"}, categories={terror: "Terror"})
    store, audit = FakeAccessRuleRepository(), FakeAuditLog()
    store.add(AccessRule(REGISTERED, Effect.BLOCK, Action.VIEW, Scope.category(terror)))
    store.add(AccessRule(Subject.user(ana), Effect.ALLOW, Action.VIEW, Scope.category(terror)))
    store.add(AccessRule(ANONYMOUS, Effect.BLOCK, Action.DOWNLOAD, Scope.clip(clip.id)))

    @contextmanager
    def console():
        yield rules_console(store, targets, audit)

    monkeypatch.setattr(access_backoffice, "_open_rules_console", console)
    mateu = MateuTest(access_backoffice)

    def open_as(role: str):
        return mateu.open("/access-rules", Identity(roles=(role,), name=role, claims={"sub": str(uuid4())}))

    return SimpleNamespace(open_as=open_as, store=store, audit=audit, ana=ana, terror=terror, clip=clip)


def rows(screen) -> list[tuple]:
    return [(row["subject"], row["effect"], row["action"], row["scope"]) for row in screen.listing().rows]


def press(screen, label: str):
    return next(button for button in screen.buttons if button.label == label).press()


@pytest.mark.http
def test_only_admins_open_it(screens) -> None:
    from mateu_ui.core.action_guard import MateuForbiddenException

    with pytest.raises(MateuForbiddenException):
        screens.open_as("user")
    assert screens.open_as("admin") is not None


@pytest.mark.http
def test_it_lists_every_rule_with_names(screens) -> None:
    assert rows(screens.open_as("admin")) == [
        ("Registrados", "Bloquear", "Ver", "Categoría «Terror»"),
        ("Usuario «ana»", "Permitir", "Ver", "Categoría «Terror»"),
        ("Anónimos", "Bloquear", "Descargar", "Vídeo «Remontada»"),
    ]


@pytest.mark.http
def test_filters_and_search(screens) -> None:
    assert [row[3] for row in rows(screens.open_as("admin").listing().filter("scope", "CLIP"))] == ["Vídeo «Remontada»"]
    assert [row[0] for row in rows(screens.open_as("admin").listing().search("ana"))] == ["Usuario «ana»"]


@pytest.mark.http
@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({}, ("Anónimos", "Bloquear", "Ver", "Instancia")),
        ({"subject": "USER", "username": "ana", "effect": "ALLOW", "action": "EMBED"}, ("Usuario «ana»", "Permitir", "Incrustar", "Instancia")),
        ({"scope": "CATEGORY", "target": "terror", "action": "INTERACT"}, ("Anónimos", "Bloquear", "Interactuar", "Categoría «Terror»")),
    ],
)
def test_an_admin_creates_a_rule_and_it_is_audited(screens, fields, expected) -> None:
    form = press(screens.open_as("admin"), "New")
    for name, value in fields.items():
        form.field(name).set(value)

    press(form, "Save")

    assert rows(screens.open_as("admin"))[-1] == expected
    assert [entry.action for entry in screens.audit.entries] == ["access.rule.create"]


@pytest.mark.http
def test_a_clip_rule_names_the_clip_by_id(screens) -> None:
    form = press(screens.open_as("admin"), "New")
    form.field("scope").set("CLIP")
    form.field("target").set(str(screens.clip.id))

    press(form, "Save")

    assert rows(screens.open_as("admin"))[-1] == ("Anónimos", "Bloquear", "Ver", "Vídeo «Remontada»")


@pytest.mark.http
@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"subject": "USER", "username": "nobody"}, "No hay ningún usuario con ese nombre."),
        ({"scope": "CATEGORY", "target": "Comedia"}, "No hay ninguna categoría con ese nombre."),
        ({"scope": "CLIP", "target": "not-an-id"}, "No hay ningún vídeo con ese id."),
        ({"subject": "REGISTERED", "scope": "CATEGORY", "target": "Terror"}, "Ya hay una regla para ese «Quién», esa acción y ese alcance."),
    ],
)
def test_a_wrong_rule_is_explained(screens, fields, message) -> None:
    form = press(screens.open_as("admin"), "New")
    for name, value in fields.items():
        form.field(name).set(value)

    assert press(form, "Save").last_message.text == message
    assert len(screens.store.rules) == 3


@pytest.mark.http
def test_an_admin_deletes_rules(screens) -> None:
    screen = screens.open_as("admin")
    screen.listing().rows[0].select()

    press(screen, "Delete")

    assert [row[0] for row in rows(screens.open_as("admin"))] == ["Usuario «ana»", "Anónimos"]
    assert [entry.action for entry in screens.audit.entries] == ["access.rule.delete"]


@pytest.mark.http
def test_the_instance_has_no_name(screens) -> None:
    screens.store.add(AccessRule(REGISTERED, Effect.BLOCK, Action.EMBED, INSTANCE))

    assert rows(screens.open_as("admin"))[-1][3] == "Instancia"
