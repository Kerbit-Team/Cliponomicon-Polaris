"""Backoffice screen «Fusionar cuentas» (B-082, phase C), driven with Mateu's test client."""

from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from mateu_ui.testing import MateuTest
from mateu_ui.uidl import Identity

from app.modules.accounts.application.merge import MergeUsers
from app.modules.accounts.application.user_management import ListUsers
from app.modules.accounts.domain.events import UsersMerged
from app.modules.accounts.domain.merge import merged_username
from app.modules.accounts.domain.user import OIDC_PASSWORD_HASH, AuthProvider, UserRole
from app.modules.accounts.entrypoints import backoffice as accounts_backoffice
from tests.factories import make_user
from tests.fakes import (
    FakeAuditLog,
    FakeClock,
    FakeOutbox,
    FakeSessionRepository,
    FakeUnitOfWork,
    FakeUserRepository,
)

CONFLICT = "Descargar en Vídeo «Final»: la cuenta que se queda permite y la otra bloquea; queda bloqueado."


@pytest.fixture
def screens(monkeypatch):
    root = make_user(username="root", role=UserRole.SUPER_ADMIN)
    boss = make_user(username="boss", role=UserRole.ADMIN)
    ana = make_user(username="ana", display_name="Ana local", bio="bio local")
    gone = make_user(username="gone", is_active=False)
    sso = make_user(
        username="ana.sso", display_name="Ana SSO", auth_provider=AuthProvider.OIDC, password_hash=OIDC_PASSWORD_HASH,
        oidc_subject="subject-ana",
    )
    users = FakeUserRepository([root, boss, ana, gone, sso])
    outbox, audit = FakeOutbox(), FakeAuditLog()
    asked = []

    def conflicts(survivor_id, removed_id):
        asked.append((survivor_id, removed_id))
        return [CONFLICT]

    @contextmanager
    def services():
        yield SimpleNamespace(
            user_repository=users,
            list_users=ListUsers(users),
            merge_users=MergeUsers(
                users, FakeSessionRepository([root, boss, ana, sso]), FakeUnitOfWork(), audit, outbox, FakeClock()
            ),
            merge_rule_conflicts=conflicts,
        )

    monkeypatch.setattr(accounts_backoffice, "_open_accounts_services", services)
    mateu = MateuTest(accounts_backoffice)

    def open_as(user):
        identity = Identity(roles=(user.role.value,), name=user.username, claims={"sub": str(user.id)})
        return mateu.open("/users-merge", identity)

    return SimpleNamespace(
        open_as=open_as, users=users, outbox=outbox, audit=audit, asked=asked, root=root, boss=boss, ana=ana,
        sso=sso,
    )


def compared(screens, keeps="LOCAL"):
    screen = screens.open_as(screens.root)
    screen.field("localId").set(str(screens.ana.id))
    screen.field("ssoId").set(str(screens.sso.id))
    screen.field("keeps").set(keeps)
    return screen.button("Comparar").press()


@pytest.mark.http
def test_only_a_super_admin_opens_the_screen(screens) -> None:
    from mateu_ui.core.action_guard import MateuForbiddenException

    with pytest.raises(MateuForbiddenException):
        screens.open_as(screens.boss)
    with pytest.raises(MateuForbiddenException):
        screens.open_as(screens.ana)
    assert screens.open_as(screens.root).title == "Fusionar cuentas"


@pytest.mark.http
def test_each_dropdown_offers_the_active_accounts_of_its_origin(screens) -> None:
    screen = screens.open_as(screens.root)

    assert [label for _, label in screen.field("localId").options] == ["ana (Ana local)", "boss", "root"]
    assert [label for _, label in screen.field("ssoId").options] == ["ana.sso (Ana SSO)"]
    assert screen.field("keeps").value == "LOCAL"
    assert not screen.state.get("comparedPair")


@pytest.mark.http
def test_comparing_names_the_value_of_each_account_and_the_rule_conflicts(screens) -> None:
    screen = compared(screens, keeps="SSO")

    assert screen.field("usernameFrom").options == [
        ("SURVIVOR", "ana.sso · de la que se queda"), ("REMOVED", "ana · de la otra"),
    ]
    assert [label for _, label in screen.field("bioFrom").options] == [
        "(sin bio) · de la que se queda", "bio local · de la otra",
    ]
    assert screens.asked == [(screens.sso.id, screens.ana.id)]
    assert screen.field("warnings").value == f"• {CONFLICT}"


@pytest.mark.http
def test_merging_ones_own_account_warns_that_the_session_closes(screens) -> None:
    screen = screens.open_as(screens.root)
    root_sso = make_user(
        username="root.sso", auth_provider=AuthProvider.OIDC, password_hash=OIDC_PASSWORD_HASH, oidc_subject="subject-root"
    )
    screens.users.users[root_sso.id] = root_sso
    screen.field("localId").set(str(screens.root.id))
    screen.field("ssoId").set(str(root_sso.id))

    screen = screen.button("Comparar").press()

    assert screen.field("warnings").value.startswith("• Tu propia cuenta está en la fusión")
    after = screen.button("Fusionar").press()
    assert after.last_message.text == "Cuentas fusionadas en «root». Tu sesión se ha cerrado: vuelve a entrar."


@pytest.mark.http
def test_comparing_without_choosing_which_account_stays_is_refused(screens) -> None:
    screen = screens.open_as(screens.root)
    screen.field("localId").set(str(screens.ana.id))
    screen.field("ssoId").set(str(screens.sso.id))
    screen.field("keeps").set(None)

    after = screen.button("Comparar").press()

    assert after.last_message.is_error
    assert not after.state.get("comparedPair")


@pytest.mark.http
def test_merge_asks_for_confirmation_and_merges_with_the_chosen_values(screens) -> None:
    screen = compared(screens)
    screen.field("usernameFrom").set("REMOVED")
    button = screen.button("Fusionar")

    action = screen._top.action(button.action_id)  # MateuTest has no public view of an action's options
    assert action["confirmationRequired"] is True
    assert action["confirmationTexts"]["title"] == "Fusionar cuentas"
    after = button.press()

    survivor, removed = screens.users.get_by_id(screens.ana.id), screens.users.get_by_id(screens.sso.id)
    assert (survivor.username, survivor.display_name, survivor.auth_provider) == ("ana.sso", "Ana local", AuthProvider.OIDC)
    assert (removed.username, removed.is_active) == (merged_username(screens.sso.id), False)
    assert [type(event) for event in screens.outbox.messages] == [UsersMerged]
    assert after.last_message.text == "Cuentas fusionadas en «ana.sso»."


@pytest.mark.http
def test_merge_refuses_a_pair_that_was_not_compared(screens) -> None:
    screen = compared(screens)
    screen.field("keeps").set("SSO")

    after = screen.button("Fusionar").press()

    assert after.last_message.is_error
    assert "Pulsa «Comparar»" in after.last_message.text
    assert screens.outbox.messages == []


@pytest.mark.http
def test_a_refusal_of_the_rules_comes_out_in_spanish(screens) -> None:
    screen = compared(screens)
    screen.field("roleFrom").set("REMOVED")  # fine; now the pair is merged by someone else first
    screens.users.update(screens.sso.id, is_active=False)

    after = screen.button("Fusionar").press()

    assert after.last_message.is_error
    assert after.last_message.text.startswith("Las dos cuentas tienen que estar activas")
