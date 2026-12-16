"""Backoffice screen «Usuarios» (step 1.3c-1), driven with Mateu's test client."""

from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from mateu_ui.testing import MateuTest
from mateu_ui.uidl import Identity

from app.modules.accounts.application.register import RegisterUser
from app.modules.accounts.application.session_management import CloseSession, CloseUserSessions, SearchSessions
from app.modules.accounts.application.user_management import ChangePassword, DeleteUser, GetUser, ListUsers, UpdateUser
from app.modules.accounts.domain.user import AuthProvider, UserRole
from app.modules.accounts.entrypoints import backoffice as accounts_backoffice
from app.modules.accounts.entrypoints.backoffice_auth import SESSION_COOKIE
from tests.factories import make_user
from tests.fakes import (
    FakeAuditLog,
    FakeClock,
    FakePasswordHasher,
    FakeSessionRepository,
    FakeUnitOfWork,
    FakeUserRepository,
)


@pytest.fixture
def screens(monkeypatch):
    root = make_user(username="root", role=UserRole.SUPER_ADMIN)
    boss = make_user(username="boss", role=UserRole.ADMIN)
    other = make_user(username="other", role=UserRole.ADMIN)
    ana = make_user(username="ana", display_name="Ana", password_hash="hashed:old")
    sso = make_user(username="sso", auth_provider=AuthProvider.OIDC)
    users = FakeUserRepository([root, boss, other, ana, sso])
    uow, audit, hasher = FakeUnitOfWork(), FakeAuditLog(), FakePasswordHasher()
    sessions, clock = FakeSessionRepository([root, boss, other, ana, sso]), FakeClock()

    @contextmanager
    def services():
        yield SimpleNamespace(
            user_repository=users,
            list_users=ListUsers(users),
            get_user=GetUser(users),
            update_user=UpdateUser(users, uow, audit, sessions, clock),
            delete_user=DeleteUser(users, uow, audit),
            change_password=ChangePassword(users, hasher, uow, audit, sessions, clock),
            close_user_sessions=CloseUserSessions(users, sessions, clock, uow, audit),
            search_sessions=SearchSessions(sessions, clock),
            close_session=CloseSession(users, sessions, clock, uow, audit),
            register_user=RegisterUser(users, hasher, uow, audit),
        )

    monkeypatch.setattr(accounts_backoffice, "_open_accounts_services", services)
    mateu = MateuTest(accounts_backoffice)

    def open_as(user, route: str = "/users", sid=None):
        claims = {"sub": str(user.id)} | ({"sid": str(sid)} if sid else {})
        identity = Identity(roles=(user.role.value,), name=user.username, claims=claims)
        return mateu.open(route, identity)

    return SimpleNamespace(
        open_as=open_as, users=users, audit=audit, root=root, boss=boss, other=other, ana=ana, sso=sso,
        sessions=sessions, clock=clock,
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
@pytest.mark.parametrize(("as_user", "code"), [(None, 401), ("ana", 403)])
def test_users_screen_is_refused_without_an_admin_session(app, client, as_user, code, monkeypatch) -> None:
    users = FakeUserRepository([make_user(username="ana")])
    app.state.backoffice_user_resolver = lambda token: users.get_by_username(token.removeprefix("token-"))
    if as_user:
        client.cookies.set(SESSION_COOKIE, f"token-{as_user}", path="/backoffice")

    response = client.post(
        "/backoffice/mateu/v3/sync/users", json={"route": "users", "actionId": "", "componentState": {}}
    )

    assert response.status_code == code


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

    assert "Usuarios > Usuarios" in shell.menu


@pytest.mark.http
def test_opening_a_row_through_http_answers_a_route_without_the_mount_point(app, client, monkeypatch) -> None:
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
    # Primer puts /backoffice in front itself; a second prefix would lead to /backoffice/backoffice/… (B-118).
    assert navigate["data"] == f"/users/{ana.id}"



# --- «Sesiones» and «Cerrar todas sus sesiones» (1.9c) ------------------------------


def open_session(w, user, **options):
    from tests.fakes import fake_session_tokens

    return fake_session_tokens(w.sessions, w.clock).open(user, remember=False, user_agent="Firefox", **options).session


@pytest.mark.http
def test_sessions_screen_shows_own_and_lower_ranks_in_spanish(screens) -> None:
    from app.modules.accounts.domain.sessions import SessionClient

    for user in (screens.root, screens.boss, screens.other):
        open_session(screens, user)
    open_session(screens, screens.ana, client=SessionClient.BACKOFFICE)

    listing = screens.open_as(screens.boss, "/sessions").listing()

    assert listing.column_labels == [
        "Id", "Usuario", "Cliente", "Navegador o programa", "Recuérdame", "Inicio", "Último uso", "Caduca", "Estado",
    ]
    assert sorted((row["username"], row["client"], row["state"]) for row in listing.rows) == [
        ("ana", "Backoffice", "Abierta"),
        ("boss", "API", "Abierta"),
    ]


@pytest.mark.http
def test_closing_sessions_from_the_screen_and_seeing_them_closed(screens) -> None:
    from app.modules.accounts.domain.sessions import RevokeReason

    session = open_session(screens, screens.ana)
    screen = screens.open_as(screens.boss, "/sessions")
    screen.listing().row(str(session.id)).select()

    result = press(screen, "Cerrar")

    assert result.last_message.text == "Cerradas: 1."
    assert screens.sessions.sessions[session.id].revoked_reason == RevokeReason.CLOSED_BY_ADMIN
    assert screens.open_as(screens.boss, "/sessions").listing().rows == []
    closed = screens.open_as(screens.boss, "/sessions").listing().filter("state", "CLOSED")
    assert [row["state"] for row in closed.listing().rows] == ["La cerró un admin"]


@pytest.mark.http
def test_the_users_listing_closes_every_session_of_the_selected_user(screens) -> None:
    open_session(screens, screens.ana)
    open_session(screens, screens.ana)

    screen = screens.open_as(screens.boss)
    row_of(screen, "ana").select()
    result = press(screen, "Cerrar sesiones")

    assert result.last_message.text == "Sesiones cerradas: 2."
    assert all(s.revoked_at is not None for s in screens.sessions.of(screens.ana.id))
    assert [entry.action for entry in screens.audit.entries] == ["user.sessions.close"]



@pytest.mark.http
def test_changing_your_own_password_in_the_backoffice_keeps_this_session(screens) -> None:
    from app.modules.accounts.domain.sessions import SessionClient

    this = open_session(screens, screens.boss, client=SessionClient.BACKOFFICE)
    other = open_session(screens, screens.boss)
    screens.boss.password_hash = "hashed:old-pass"
    editor = press(row_of(screens.open_as(screens.boss, sid=this.id), "boss").open(), "Edit")
    editor.field("currentPassword").set("old-pass")
    editor.field("newPassword").set("brand-new-pass")

    result = press(editor, "Save")

    assert not result.last_message.is_error
    assert screens.sessions.sessions[this.id].revoked_at is None
    assert screens.sessions.sessions[other.id].revoked_at is not None


# --- Mateu's English texts in Spanish (B-119) ----------------------------------------


def _labels(node) -> list[str]:
    if isinstance(node, dict):
        own = [node["label"]] if node.get("type") == "Button" else []
        return own + [label for value in node.values() for label in _labels(value)]
    if isinstance(node, list):
        return [label for value in node for label in _labels(value)]
    return []


@pytest.mark.http
def test_mateu_buttons_reach_the_browser_in_spanish(app, client, monkeypatch) -> None:
    root = make_user(username="root", role=UserRole.SUPER_ADMIN)
    users = FakeUserRepository([root, make_user(username="Delete")])

    @contextmanager
    def services():
        yield SimpleNamespace(user_repository=users, list_users=ListUsers(users), get_user=GetUser(users))

    monkeypatch.setattr(accounts_backoffice, "_open_accounts_services", services)
    app.state.backoffice_user_resolver = lambda token: root
    client.cookies.set(SESSION_COOKIE, "token-root", path="/backoffice")

    answer = client.post(
        "/backoffice/mateu/v3/sync/users", json={"route": "users", "actionId": "", "componentState": {}}
    ).json()

    labels = _labels(answer)
    assert "Nuevo" in labels and "New" not in labels
    # Data is never translated: a user called «Delete» keeps its name.
    search = client.post(
        "/backoffice/mateu/v3/sync/users", json={"route": "users", "actionId": "search", "componentState": {}}
    ).text
    assert '"Delete"' in search


@pytest.mark.unit
def test_translate_mateu_texts_touches_only_mateu_places() -> None:
    from app.bootstrap.backoffice.mount import translate_mateu_texts

    payload = {
        "toolbar": [{"type": "Button", "label": "Save"}, {"type": "Button", "label": "Reprocesar"}],
        "drawer": {"type": "Drawer", "headerTitle": "Edit"},
        "messages": [{"variant": "success", "text": "Saved"}],
        "rows": [{"title": "Delete", "label": "Cancel"}],
    }

    assert translate_mateu_texts(payload) is True
    assert payload == {
        "toolbar": [{"type": "Button", "label": "Guardar"}, {"type": "Button", "label": "Reprocesar"}],
        "drawer": {"type": "Drawer", "headerTitle": "Editar"},
        "messages": [{"variant": "success", "text": "Guardado"}],
        "rows": [{"title": "Delete", "label": "Cancel"}],
    }
    assert translate_mateu_texts(payload) is False


@pytest.mark.unit
def test_actions_that_ask_first_get_a_spanish_confirmation() -> None:
    from app.bootstrap.backoffice.mount import CONFIRMATION_TEXTS, DELETE_CONFIRMATION_TEXTS, translate_mateu_texts

    own = {"title": "¿Revocar?"}
    payload = {
        "actions": [
            {"id": "action-on-row-reprocess", "confirmationRequired": True, "confirmationTexts": None},
            {"id": "deleteSelected", "confirmationRequired": True},
            {"id": "revoke", "confirmationRequired": True, "confirmationTexts": own},
            {"id": "search", "confirmationRequired": False},
        ]
    }

    assert translate_mateu_texts(payload) is True
    reprocess, delete, revoke, search = payload["actions"]
    assert reprocess["confirmationTexts"] == CONFIRMATION_TEXTS
    assert delete["confirmationTexts"] == DELETE_CONFIRMATION_TEXTS
    assert revoke["confirmationTexts"] is own and "confirmationTexts" not in search
