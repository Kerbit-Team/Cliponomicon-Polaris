"""Login, refresh and logout through HTTP with the real use cases and an in-memory session table (B-067)."""

import pytest

from app.modules.accounts.domain.sessions import RevokeReason
from app.modules.accounts.public import RefreshTokenDelivery, SessionSettings
from app.modules.accounts.wiring import get_password_hasher, get_user_repository
from config.settings import settings
from tests.fakes import FakePasswordHasher


@pytest.fixture
def alice(app, monkeypatch, user_factory, user_repository):
    monkeypatch.setattr(settings, "secret_key", "test-secret")
    user = user_repository.add(user_factory(username="alice", password_hash="hashed:secret"))
    app.dependency_overrides[get_user_repository] = lambda: user_repository
    app.dependency_overrides[get_password_hasher] = FakePasswordHasher
    return user


def sign_in(client, **extra):
    return client.post("/auth/login", json={"username": "alice", "password": "secret", **extra})


def set_cookie_header(response) -> str:
    [header] = [v for k, v in response.headers.multi_items() if k == "set-cookie" and v.startswith("refresh_token=")]
    return header


@pytest.mark.http
def test_cookie_mode_signs_in_refreshes_and_logs_out(client, alice, session_repository) -> None:
    login = sign_in(client, remember_me=False)

    assert login.status_code == 200 and login.json()["refresh_token"] is None
    header = set_cookie_header(login).lower()
    assert "httponly" in header and "samesite=strict" in header and "path=/auth" in header
    assert "max-age" not in header and "expires" not in header  # without «Recuérdame»: a browser-session cookie
    first = client.cookies["refresh_token"]

    refreshed = client.post("/auth/refresh")  # no body: the cookie is enough
    assert refreshed.status_code == 200 and refreshed.json()["access_token"]
    assert refreshed.json()["refresh_token"] is None
    assert client.cookies["refresh_token"] != first

    assert client.post("/auth/logout").status_code == 204
    assert "refresh_token" not in client.cookies
    [session] = session_repository.of(alice.id)
    assert session.revoked_reason == RevokeReason.LOGOUT
    assert client.post("/auth/refresh").status_code == 401


@pytest.mark.http
def test_remember_me_gives_a_cookie_that_outlives_the_browser(client, alice, session_repository) -> None:
    login = sign_in(client, remember_me=True)

    assert "max-age=" in set_cookie_header(login).lower()
    [session] = session_repository.of(alice.id)
    assert session.remember is True


@pytest.mark.http
def test_login_form_accepts_remember_me(client, alice, session_repository) -> None:
    response = client.post("/auth/login", data={"username": "alice", "password": "secret", "remember_me": "on"})

    assert response.status_code == 200
    [session] = session_repository.of(alice.id)
    assert session.remember is True


@pytest.mark.http
def test_body_mode_returns_the_token_and_sets_no_cookie(configure, client, alice, session_repository) -> None:
    # No grace window, so the reuse right after the refresh counts as theft.
    configure(SessionSettings, refresh_token_delivery=RefreshTokenDelivery.BODY, reuse_grace_seconds=0)
    login = sign_in(client)

    token = login.json()["refresh_token"]
    assert token and "refresh_token" not in client.cookies
    refreshed = client.post("/auth/refresh", json={"refresh_token": token})
    assert refreshed.status_code == 200 and refreshed.json()["refresh_token"] not in (None, token)

    # The old token comes back: the session is revoked, the new token stops working too.
    assert client.post("/auth/refresh", json={"refresh_token": token}).status_code == 401
    new_token = refreshed.json()["refresh_token"]
    assert client.post("/auth/refresh", json={"refresh_token": new_token}).status_code == 401
    [session] = session_repository.of(alice.id)
    assert session.revoked_reason == RevokeReason.REUSED

    assert client.post("/auth/logout", json={"refresh_token": new_token}).status_code == 204


@pytest.mark.http
def test_failed_refresh_drops_the_cookie(client, alice) -> None:
    client.cookies.set("refresh_token", "garbage", path="/auth")

    response = client.post("/auth/refresh")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert set_cookie_header(response).lower().count("max-age=0") == 1


@pytest.mark.http
def test_logout_without_a_session_still_answers_204(client) -> None:
    assert client.post("/auth/logout").status_code == 204


@pytest.mark.http
def test_cookie_domain_comes_from_the_settings(configure, client, alice) -> None:
    configure(SessionSettings, cookie_domain="example.com")

    assert "domain=example.com" in set_cookie_header(sign_in(client)).lower()


@pytest.mark.http
def test_two_tabs_refreshing_at_once_keep_the_session(client, alice, session_repository) -> None:
    sign_in(client)
    shared = client.cookies["refresh_token"]

    assert client.post("/auth/refresh").status_code == 200
    client.cookies.set("refresh_token", shared, path="/auth")  # the second tab still sends the old cookie
    assert client.post("/auth/refresh").status_code == 200

    [session] = session_repository.of(alice.id)
    assert session.revoked_at is None


@pytest.mark.http
def test_an_empty_body_falls_back_to_the_cookie(client, alice) -> None:
    sign_in(client)

    assert client.post("/auth/refresh", json={}).status_code == 200
    assert client.post("/auth/logout", json={"refresh_token": None}).status_code == 204


def waiting_code(session_repository, user) -> str:
    from app.modules.accounts.application.sessions import SessionTokens
    from app.modules.accounts.domain.sessions import SessionPolicy
    from app.shared.infrastructure.db.types import utc_now

    tokens = SessionTokens(session_repository, SessionPolicy, utc_now)
    return tokens.open(user, remember=False, user_agent=None, for_exchange=True).refresh_token


@pytest.mark.http
def test_oidc_exchange_sets_the_cookie_and_works_once(configure, client, alice, session_repository) -> None:
    from app.modules.accounts.public import OidcSettings

    configure(OidcSettings, enabled=True)
    code = waiting_code(session_repository, alice)

    response = client.post("/auth/oidc/exchange", json={"code": code})

    assert response.status_code == 200
    assert response.json()["access_token"] and response.json()["refresh_token"] is None
    assert response.json()["user"]["username"] == "alice"
    assert client.post("/auth/refresh").status_code == 200

    again = client.post("/auth/oidc/exchange", json={"code": code})
    assert again.status_code == 401 and again.json()["detail"] == "Invalid or expired code"
    [session] = session_repository.of(alice.id)
    assert session.revoked_reason == RevokeReason.CODE_REUSED


@pytest.mark.http
def test_oidc_exchange_in_body_mode_returns_the_refresh_token(configure, client, alice, session_repository) -> None:
    from app.modules.accounts.public import OidcSettings

    configure(OidcSettings, enabled=True)
    configure(SessionSettings, refresh_token_delivery=RefreshTokenDelivery.BODY)

    response = client.post("/auth/oidc/exchange", json={"code": waiting_code(session_repository, alice)})

    assert response.status_code == 200 and response.json()["refresh_token"]
    assert "refresh_token" not in client.cookies


@pytest.mark.http
def test_oidc_exchange_needs_oidc_enabled(client, alice, session_repository) -> None:
    response = client.post("/auth/oidc/exchange", json={"code": waiting_code(session_repository, alice)})

    assert response.status_code == 503


# --- listing and closing sessions (1.9c) -------------------------------------------


def bearer(response) -> dict:
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.mark.http
def test_my_sessions_list_marks_the_current_one_and_closes_the_others(client, alice, session_repository) -> None:
    first = sign_in(client)
    client.cookies.clear()
    second = sign_in(client, remember_me=True)

    listed = client.get("/auth/sessions", headers=bearer(second))
    assert listed.status_code == 200
    assert sorted((row["current"], row["remember"], row["client"]) for row in listed.json()) == [
        (False, False, "api"),
        (True, True, "api"),
    ]

    assert client.delete("/auth/sessions?keep_current=true", headers=bearer(second)).status_code == 204
    [left] = client.get("/auth/sessions", headers=bearer(second)).json()
    assert left["current"] is True
    assert client.get("/auth/sessions", headers=bearer(first)).json() == [left | {"current": False}]


@pytest.mark.http
def test_closing_one_session_by_id_and_404_for_anything_else(client, alice, session_repository) -> None:
    login = sign_in(client)
    [row] = client.get("/auth/sessions", headers=bearer(login)).json()

    assert client.delete(f"/auth/sessions/{row['id']}", headers=bearer(login)).status_code == 204
    assert client.delete(f"/auth/sessions/{row['id']}", headers=bearer(login)).status_code == 404
    assert client.post("/auth/refresh").status_code == 401  # its refresh token no longer works
    [session] = session_repository.of(alice.id)
    assert session.revoked_reason == RevokeReason.CLOSED


@pytest.mark.http
def test_closing_all_without_keep_current_closes_this_one_too(client, alice) -> None:
    login = sign_in(client)

    assert client.delete("/auth/sessions", headers=bearer(login)).status_code == 204
    assert client.get("/auth/sessions", headers=bearer(login)).json() == []


@pytest.mark.http
def test_sessions_need_a_signed_in_user(client) -> None:
    assert client.get("/auth/sessions").status_code == 401


@pytest.mark.http
def test_admin_lists_and_closes_the_sessions_of_a_user(app, client, alice, user_factory, user_repository) -> None:
    from app.modules.accounts.domain.user import UserRole

    boss = user_repository.add(user_factory(username="boss", role=UserRole.ADMIN, password_hash="hashed:boss-pass"))
    sign_in(client)
    client.cookies.clear()
    admin = client.post("/auth/login", json={"username": "boss", "password": "boss-pass"})

    listed = client.get(f"/users/{alice.id}/sessions", headers=bearer(admin))
    assert listed.status_code == 200 and len(listed.json()) == 1
    assert client.delete(f"/users/{alice.id}/sessions", headers=bearer(admin)).status_code == 204
    assert client.get(f"/users/{alice.id}/sessions", headers=bearer(admin)).json() == []

    alice_login = sign_in(client)
    assert client.get(f"/users/{boss.id}/sessions", headers=bearer(alice_login)).status_code == 403


@pytest.mark.http
def test_changing_your_password_keeps_this_session_and_closes_the_rest(client, alice, session_repository) -> None:
    other = sign_in(client)
    client.cookies.clear()
    this = sign_in(client)

    response = client.patch(
        f"/users/{alice.id}/password",
        json={"current_password": "secret", "new_password": "another-secret"},
        headers=bearer(this),
    )

    assert response.status_code == 204
    assert [row["current"] for row in client.get("/auth/sessions", headers=bearer(this)).json()] == [True]
    assert other.status_code == 200
