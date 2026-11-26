"""Backoffice screen «Usuarios» (step 1.3c-1), driven with Mateu's test client."""

from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from mateu_ui.testing import MateuTest
from mateu_ui.uidl import Identity

from app.modules.accounts.application.register import RegisterUser
from app.modules.accounts.application.user_management import ChangePassword, DeleteUser, GetUser, ListUsers, UpdateUser
from app.modules.accounts.domain.user import AuthProvider, UserRole
from app.modules.accounts.entrypoints import backoffice as accounts_backoffice
from app.modules.accounts.entrypoints.backoffice_auth import SESSION_COOKIE
from tests.factories import make_user
from tests.fakes import FakeAuditLog, FakePasswordHasher, FakeUnitOfWork, FakeUserRepository


@pytest.fixture
def screens(monkeypatch):
    root = make_user(username="root", role=UserRole.SUPER_ADMIN)
    boss = make_user(username="boss", role=UserRole.ADMIN)
    other = make_user(username="other", role=UserRole.ADMIN)
    ana = make_user(username="ana", display_name="Ana", password_hash="hashed:old")
    sso = make_user(username="sso", auth_provider=AuthProvider.OIDC)
    users = FakeUserRepository([root, boss, other, ana, sso])
    uow, audit, hasher = FakeUnitOfWork(), FakeAuditLog(), FakePasswordHasher()

    @contextmanager
    def services():
        yield SimpleNamespace(
            user_repository=users,
            list_users=ListUsers(users),
            get_user=GetUser(users),
            update_user=UpdateUser(users, uow, audit),
            delete_user=DeleteUser(users, uow, audit),
            change_password=ChangePassword(users, hasher, uow, audit),
            register_user=RegisterUser(users, hasher, uow, audit),
        )

    monkeypatch.setattr(accounts_backoffice, "_open_accounts_services", services)
    mateu = MateuTest(accounts_backoffice)

    def open_as(user, route: str = "/users"):
        identity = Identity(roles=(user.role.value,), name=user.username, claims={"sub": str(user.id)})
        return mateu.open(route, identity)

    return SimpleNamespace(
        open_as=open_as, users=users, audit=audit, root=root, boss=boss, other=other, ana=ana, sso=sso
    )


def usernames(screen) -> set[str]:
    return {row["username"] for row in screen.listing().rows}


def row_of(screen, username: str):
    return next(row for row in screen.listing().rows if row["username"] == username)


def press(screen, label: str):
    return next(button for button in screen.buttons if button.label == label).press()


def editor_of(w, actor, username: str):
    return press(row_of(w.open_as(actor), username).open(), "Edit")


@pytest.mark.http
@pytest.mark.parametrize("as_user", [None, "ana"])
def test_users_screen_is_refused_without_an_admin_session(app, client, as_user, monkeypatch) -> None:
    users = FakeUserRepository([make_user(username="ana")])
    app.state.backoffice_user_resolver = lambda token: users.get_by_username(token.removeprefix("token-"))
    if as_user:
        client.cookies.set(SESSION_COOKIE, f"token-{as_user}", path="/backoffice")

    response = client.post(
        "/backoffice/mateu/v3/sync/users", json={"route": "users", "actionId": "", "componentState": {}}
    )

    assert response.status_code == 403


@pytest.mark.http
def test_each_admin_sees_only_the_accounts_below_their_rank(screens) -> None:
    assert usernames(screens.open_as(screens.boss)) == {"boss", "ana", "sso"}
    assert usernames(screens.open_as(screens.root)) == {"root", "boss", "other", "ana", "sso"}


@pytest.mark.http
def test_listing_shows_spanish_columns_and_values(screens) -> None:
    listing = screens.open_as(screens.root).listing()

    assert listing.column_labels == ["Usuario", "Nombre", "Rol", "Origen", "Activo", "Último acceso"]
    ana = row_of(screens.open_as(screens.root), "ana")
    assert (ana["displayName"], ana["role"], ana["origin"]) == ("Ana", "Usuario", "Local")
    assert row_of(screens.open_as(screens.root), "sso")["origin"] == "OIDC"


@pytest.mark.http
def test_search_matches_username_or_name(screens) -> None:
    screen = screens.open_as(screens.root).listing().search("an")

    assert usernames(screen) == {"ana"}


@pytest.mark.http
def test_admin_creates_a_user_and_it_is_audited(screens) -> None:
    form = press(screens.open_as(screens.boss), "New")
    form.field("username").set("eve")
    form.field("password").set("long-secret")

    press(form, "Save")

    eve = screens.users.get_by_username("eve")
    assert eve is not None and eve.role == UserRole.USER
    assert [entry.action for entry in screens.audit.entries] == ["user.create"]


@pytest.mark.http
def test_admin_cannot_create_another_admin(screens) -> None:
    form = press(screens.open_as(screens.boss), "New")
    form.field("username").set("eve")
    form.field("password").set("long-secret")
    form.field("role").set("ADMIN")

    result = press(form, "Save")

    assert result.last_message.text == "No puedes crear un usuario con ese rol."
    assert screens.users.get_by_username("eve") is None


@pytest.mark.http
def test_new_user_form_never_offers_super_admin(screens) -> None:
    form = press(screens.open_as(screens.root), "New")

    assert [label for _, label in form.field("role").options] == ["Usuario", "Admin"]


@pytest.mark.http
def test_super_admin_promotes_a_user_and_the_change_is_audited(screens) -> None:
    editor = editor_of(screens, screens.root, "ana")
    editor.field("role").set("ADMIN")

    press(editor, "Save")

    assert screens.ana.role == UserRole.ADMIN
    [entry] = screens.audit.entries
    assert entry.action == "user.update"
    assert entry.metadata == {"changes": {"role": {"before": "user", "after": "admin"}}}


@pytest.mark.http
def test_editing_your_own_profile_does_not_touch_your_role(screens) -> None:
    editor = editor_of(screens, screens.boss, "boss")
    editor.field("bio").set("Hola")

    result = press(editor, "Save")

    assert not result.last_message.is_error
    assert screens.boss.bio == "Hola" and screens.boss.role == UserRole.ADMIN


@pytest.mark.http
def test_you_cannot_deactivate_yourself(screens) -> None:
    editor = editor_of(screens, screens.boss, "boss")
    editor.field("isActive").set(False)

    result = press(editor, "Save")

    assert result.last_message.text == "No puedes cambiar tu propio rol ni desactivar tu cuenta."
    assert screens.boss.is_active


@pytest.mark.http
def test_admin_sets_a_password_without_the_current_one(screens) -> None:
    editor = editor_of(screens, screens.boss, "ana")
    editor.field("newPassword").set("brand-new-pass")

    press(editor, "Save")

    assert screens.ana.password_hash == "hashed:brand-new-pass"
    [entry] = screens.audit.entries
    assert entry.action == "user.password.set"
    assert "brand-new-pass" not in str(entry.metadata)


@pytest.mark.http
def test_oidc_accounts_have_no_password_here(screens) -> None:
    editor = editor_of(screens, screens.boss, "sso")
    editor.field("newPassword").set("brand-new-pass")

    result = press(editor, "Save")

    assert result.last_message.text == "Las cuentas OIDC no tienen contraseña aquí: se cambia en el proveedor."


@pytest.mark.http
def test_admin_deletes_a_user_and_it_is_audited(screens) -> None:
    screen = screens.open_as(screens.boss)
    row_of(screen, "ana").select()

    press(screen, "Delete")

    assert screens.users.get_by_id(screens.ana.id) is None
    assert [entry.action for entry in screens.audit.entries] == ["user.delete"]


@pytest.mark.http
def test_a_super_admin_is_never_deleted(screens) -> None:
    screen = screens.open_as(screens.root)
    row_of(screen, "root").select()

    result = press(screen, "Delete")

    assert result.last_message.text == "Un super admin no se puede borrar."
    assert screens.users.get_by_id(screens.root.id) is not None


@pytest.mark.http
def test_menu_has_the_users_screen(screens, quiet_status_panel) -> None:
    from app.bootstrap.backoffice import status as status_backoffice
    from app.bootstrap.backoffice.shell import build_shell

    shell = MateuTest(build_shell([]), status_backoffice, accounts_backoffice).open("/", Identity(roles=("admin",), name="boss", claims={"sub": "00000000-0000-0000-0000-000000000001"}))

    assert "Usuarios" in shell.menu


@pytest.mark.unit
def test_navigations_get_the_backoffice_prefix_once() -> None:
    from app.bootstrap.backoffice.mount import prefix_navigations

    payload = {
        "commands": [
            {"type": "NavigateTo", "data": "/users/42"},
            {"type": "NavigateTo", "data": "/backoffice/settings/cors"},
            {"type": "NavigateTo", "data": "https://example.com/x"},
            {"type": "MarkAsClean", "data": "/users"},
        ]
    }

    assert prefix_navigations(payload) is True
    assert [command["data"] for command in payload["commands"]] == [
        "/backoffice/users/42",
        "/backoffice/settings/cors",
        "https://example.com/x",
        "/users",
    ]


@pytest.mark.http
def test_opening_a_row_through_http_stays_inside_the_backoffice(app, client, monkeypatch) -> None:
    root = make_user(username="root", role=UserRole.SUPER_ADMIN)
    ana = make_user(username="ana")
    users = FakeUserRepository([root, ana])

    @contextmanager
    def services():
        yield SimpleNamespace(user_repository=users, list_users=ListUsers(users), get_user=GetUser(users))

    monkeypatch.setattr(accounts_backoffice, "_open_accounts_services", services)
    app.state.backoffice_user_resolver = lambda token: root
    client.cookies.set(SESSION_COOKIE, "token-root", path="/backoffice")
    sync = lambda body: client.post("/backoffice/mateu/v3/sync/users", json={"route": "users", **body})  # noqa: E731
    # "view" is the action of the clickable username column, as the renderer sends it.
    answer = sync(
        {"actionId": "view", "componentState": {}, "parameters": {"_clickedRow": {"id": str(ana.id)}, "id": str(ana.id)}}
    ).json()

    [navigate] = [command for command in answer["commands"] if command["type"] == "NavigateTo"]
    assert navigate["data"] == f"/backoffice/users/{ana.id}"
