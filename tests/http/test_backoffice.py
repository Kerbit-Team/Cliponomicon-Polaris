from types import SimpleNamespace

import pytest

from app.modules.accounts.domain.sessions import SessionClient

from app.bootstrap.backoffice.mount import enable_row_selection
from app.modules.accounts.application.login import LoginUser
from app.modules.accounts.domain.user import UserRole
from app.modules.accounts.entrypoints.backoffice_auth import SESSION_COOKIE
from app.modules.accounts.wiring import get_login_user
from config.settings import APP_VERSION
from tests.fakes import (
    FakeAccessTokenService,
    FakeSessionRepository,
    FakePasswordHasher,
    FakeUnitOfWork,
    FakeUserRepository,
    fake_session_tokens,
)

SYNC = "/backoffice/mateu/v3/sync"


def view_state(response) -> dict:
    return response.json()["fragments"][0]["state"]


@pytest.fixture
def backoffice(app, client, user_factory, quiet_status_panel):
    """Users by role; the session cookie holds 'token-<username>'."""
    users = FakeUserRepository(
        [
            user_factory(username="root", role=UserRole.SUPER_ADMIN),
            user_factory(username="boss", role=UserRole.ADMIN),
            user_factory(username="ana", role=UserRole.USER),
            user_factory(username="gone", role=UserRole.ADMIN, is_active=False),
        ]
    )

    def resolve(token: str):
        user = users.get_by_username(token.removeprefix("token-"))
        return user if user is not None and user.is_active else None

    app.state.backoffice_user_resolver = resolve

    quiet_status_panel.users = users

    def sync(route: str, action: str = "", *, as_user: str | None = None, state: dict | None = None):
        client.cookies.clear()
        if as_user is not None:
            client.cookies.set(SESSION_COOKIE, f"token-{as_user}", path="/backoffice")
        return client.post(
            f"{SYNC}/{route}",
            json={"route": route, "actionId": action, "componentState": state or {}},
        )

    def use_login(token_for: str | None = None):
        access_tokens = FakeAccessTokenService(token=f"token-{token_for}" if token_for else "token")
        app.dependency_overrides[get_login_user] = lambda: LoginUser(
            users, FakePasswordHasher(), access_tokens, fake_session_tokens(sessions), FakeUnitOfWork()
        )

    sessions = FakeSessionRepository()
    return SimpleNamespace(users=users, sync=sync, use_login=use_login, sessions=sessions)


@pytest.mark.http
@pytest.mark.parametrize(("as_user", "code"), [(None, 401), ("gone", 401), ("nobody", 401), ("ana", 403)])
def test_status_view_is_refused_without_an_admin_session(backoffice, as_user, code) -> None:
    """Without a session, 401: the client goes to the login. With one that lacks the role, 403: it stays."""
    assert backoffice.sync("status", as_user=as_user).status_code == code


def metric_cards(response) -> dict[str, dict]:
    """The «Estado» cards of a sync answer, by title."""
    found = {}

    def walk(node):
        if isinstance(node, dict):
            if node.get("type") == "MetricCard":
                found[node["title"]] = node
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(response.json())
    return found


@pytest.mark.http
@pytest.mark.parametrize("as_user", ["root", "boss"])
def test_status_view_shows_accounts_overview_to_admins(backoffice, as_user) -> None:
    response = backoffice.sync("status", as_user=as_user)

    assert response.status_code == 200
    assert "Estado de la instancia" in response.text and f"Versión {APP_VERSION}" in response.text
    users = metric_cards(response)["Usuarios"]
    # With a super admin the card is not marked as a problem.
    assert (users["value"], users["description"], users.get("style")) == ("4", "3 activos", None)


@pytest.mark.http
def test_status_view_refresh_reloads_data(backoffice, user_factory) -> None:
    backoffice.users.add(user_factory(username="new"))

    response = backoffice.sync("status", "refresh", as_user="root")

    assert response.status_code == 200
    assert metric_cards(response)["Usuarios"]["value"] == "5"


@pytest.mark.http
def test_undeclared_action_is_refused(backoffice) -> None:
    assert backoffice.sync("status", "dropTables", as_user="root").status_code == 403


@pytest.mark.http
def test_login_page_keeps_only_backoffice_continue_paths(client) -> None:
    page = client.get("/backoffice/login", params={"continue": "http://testserver/backoffice/status"})
    assert page.status_code == 200
    assert 'value="/backoffice/status"' in page.text

    for evil in ["https://evil.example/backoffice/x", "//evil.example/x", "/videos", "javascript:alert(1)"]:
        page = client.get("/backoffice/login", params={"continue": evil})
        assert 'value="/backoffice/"' in page.text, evil


@pytest.mark.http
@pytest.mark.parametrize("as_user", ["root", "boss"])
def test_the_login_page_is_skipped_with_a_good_session(backoffice, client, as_user) -> None:
    """Mateu's client comes back here after a sign-in it did not start: the password was asked twice."""
    client.cookies.set(SESSION_COOKIE, f"token-{as_user}", path="/backoffice")

    for target, expected in [
        ("http://testserver/backoffice/status?x=1", "/backoffice/status?x=1"),
        ("https://evil.example/backoffice/x", "/backoffice/"),
        (None, "/backoffice/"),
    ]:
        params = {"continue": target} if target else {}
        page = client.get("/backoffice/login", params=params, follow_redirects=False)
        assert (page.status_code, page.headers["location"]) == (303, expected)


@pytest.mark.http
@pytest.mark.parametrize("as_user", ["ana", "gone", "nobody"])
def test_the_login_page_stays_without_a_session_that_may_enter(backoffice, client, as_user) -> None:
    client.cookies.set(SESSION_COOKIE, f"token-{as_user}", path="/backoffice")

    page = client.get("/backoffice/login", follow_redirects=False)

    assert page.status_code == 200 and 'name="password"' in page.text


@pytest.mark.http
def test_login_sets_httponly_cookie_and_redirects(backoffice, client) -> None:
    backoffice.use_login(token_for="boss")

    response = client.post(
        "/backoffice/login",
        data={"username": "boss", "password": "password", "continue": "/backoffice/status"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"] == "/backoffice/status"
    cookie = response.headers["set-cookie"]
    # The token of a backoffice session (1.9c), as a browser-session cookie without «Recuérdame».
    [session] = backoffice.sessions.sessions.values()
    assert f"{SESSION_COOKIE}={session.id}." in cookie
    assert session.client == SessionClient.BACKOFFICE and not session.remember
    assert "HttpOnly" in cookie
    assert "Path=/backoffice" in cookie
    assert "SameSite=strict" in cookie
    assert "Max-Age" not in cookie


@pytest.mark.http
def test_login_rejects_wrong_password(backoffice, client) -> None:
    backoffice.use_login()

    response = client.post("/backoffice/login", data={"username": "boss", "password": "wrong"}, follow_redirects=False)

    assert response.status_code == 401
    assert "incorrectos" in response.text
    assert "set-cookie" not in response.headers


@pytest.mark.http
def test_login_refuses_users_without_backoffice_access(backoffice, client) -> None:
    backoffice.use_login()

    response = client.post("/backoffice/login", data={"username": "ana", "password": "password"}, follow_redirects=False)

    assert response.status_code == 403
    assert "set-cookie" not in response.headers


@pytest.mark.http
def test_logout_clears_the_cookie(client) -> None:
    response = client.get("/backoffice/logout", follow_redirects=False)

    assert response.status_code == 303
    assert f'{SESSION_COOKIE}=""' in response.headers["set-cookie"]


@pytest.mark.http
def test_api_routes_are_not_affected(client) -> None:
    assert client.get("/health").json() == {"status": "ok"}
    assert "/backoffice/login" not in client.get("/openapi.json").text



@pytest.mark.http
def test_remember_me_keeps_the_backoffice_cookie_and_logout_closes_the_session(backoffice, client) -> None:
    from app.modules.accounts.domain.sessions import RevokeReason
    from app.modules.accounts.wiring import get_backoffice_logout
    from app.modules.accounts.application.sessions import Logout
    from tests.fakes import FakeClock

    backoffice.use_login(token_for="boss")
    response = client.post(
        "/backoffice/login",
        data={"username": "boss", "password": "password", "remember_me": "on"},
        follow_redirects=False,
    )

    assert "Max-Age=7776000" in response.headers["set-cookie"]  # the 90-day cap; the server ends it sooner
    [session] = backoffice.sessions.sessions.values()
    assert session.remember is True
    client.app.dependency_overrides[get_backoffice_logout] = lambda: Logout(
        backoffice.sessions, FakeClock(), FakeUnitOfWork(), SessionClient.BACKOFFICE
    )
    client.cookies.set(SESSION_COOKIE, response.cookies[SESSION_COOKIE], path="/backoffice")

    logout = client.get("/backoffice/logout", follow_redirects=False)

    assert logout.status_code == 303
    assert backoffice.sessions.sessions[session.id].revoked_reason == RevokeReason.LOGOUT


@pytest.mark.http
@pytest.mark.parametrize(("needs_rows", "enabled"), [(True, True), (False, False)])
def test_a_listing_shows_the_checkboxes_only_if_a_button_needs_rows(needs_rows, enabled) -> None:
    """Mateu's renderer draws them only with rowsSelectionEnabled; MateuTest selects without it."""
    listing = {"rowsSelectionEnabled": False, "toolbar": [{"label": "Lanzar ahora", "rowsSelectedRequired": needs_rows}]}

    assert enable_row_selection({"fragments": [{"component": listing}]}) is enabled
    assert listing["rowsSelectionEnabled"] is enabled
