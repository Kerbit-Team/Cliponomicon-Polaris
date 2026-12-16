from dataclasses import dataclass

from uuid import uuid4

import pytest

from app.modules.accounts.application.login import (
    InactiveUserError,
    InvalidCredentialsError,
    LoginResult,
)
from app.modules.accounts.application.oidc_login import OidcAuthenticationError, OidcLoginCommand
from app.modules.accounts.application.register import (
    RegisterUser,
    PublicUser,
    UsernameAlreadyExistsError,
)
from app.modules.accounts.entrypoints.auth_routes import get_current_user, get_login_user
from app.modules.accounts.entrypoints.auth_routes import get_register_user, require_admin
from app.modules.accounts.wiring import get_oidc_login
from app.modules.accounts.domain.user import UserRole
from app.modules.accounts.public import OidcSettings
from tests.fakes import FakePasswordHasher, FakeUnitOfWork, FakeUserRepository, stub_session


@dataclass
class StubLoginUser:
    result: LoginResult | None = None
    error: Exception | None = None

    def execute(self, command):
        self.command = command
        if self.error is not None:
            raise self.error

        return self.result


@dataclass
class StubRegisterUser:
    result: PublicUser | None = None
    error: Exception | None = None

    def execute(self, command, actor=None):
        self.command = command
        self.actor = actor
        if self.error is not None:
            raise self.error

        return self.result


@dataclass
class StubOidcLogin:
    result: LoginResult | None = None
    error: Exception | None = None

    def authorization_url(self, *, state: str, redirect_uri: str) -> str:
        self.state = state
        self.redirect_uri = redirect_uri
        return f"https://keycloak.example/auth?state={state}"

    def execute(self, command: OidcLoginCommand) -> LoginResult:
        self.command = command
        if self.error is not None:
            raise self.error

        assert self.result is not None
        return self.result

    def start_exchange(self, command: OidcLoginCommand) -> str:
        self.command = command
        if self.error is not None:
            raise self.error
        return "one-time-code"


@pytest.mark.http
def test_login_returns_token_for_valid_credentials(app, client, user_factory) -> None:
    user = user_factory(username="alice")
    login_user = StubLoginUser(
        result=LoginResult(
            access_token="token-123",
            refresh_token="refresh-token-123",
            token_type="bearer",
            session=stub_session(user.id),
            user=PublicUser(
                id=user.id,
                username=user.username,
                display_name=user.display_name,
                bio=user.bio,
                ldap=user.ldap,
                role=user.role,
                is_active=user.is_active,
                last_seen_version=user.last_seen_version,
                last_login_at=user.last_login_at,
                created_at=user.created_at,
                updated_at=user.updated_at,
            ),
        )
    )
    app.dependency_overrides[get_login_user] = lambda: login_user

    response = client.post(
        "/auth/login",
        json={"username": "alice", "password": "supersecret"},
    )

    assert response.status_code == 200
    assert response.json()["access_token"] == "token-123"
    # Cookie mode by default (decision 30b): the refresh token is not in the body.
    assert response.json()["refresh_token"] is None
    assert response.cookies["refresh_token"] == "refresh-token-123"
    assert response.json()["token_type"] == "bearer"
    assert response.json()["user"]["username"] == "alice"
    assert login_user.command.username == "alice"
    assert login_user.command.password == "supersecret"


@pytest.mark.http
def test_oidc_authorize_and_callback_return_internal_token(
    configure,
    app,
    client,
    monkeypatch,
    user_factory,
) -> None:
    configure(OidcSettings, enabled=True)
    configure(OidcSettings, redirect_uri="https://api.example.com/auth/oidc/callback")
    user = user_factory(username="alice")
    oidc_login = StubOidcLogin(
        result=LoginResult(
            access_token="oidc-token",
            refresh_token="oidc-refresh-token",
            token_type="bearer",
            session=stub_session(user.id),
            user=PublicUser(
                id=user.id,
                username=user.username,
                display_name=user.display_name,
                bio=user.bio,
                ldap=True,
                role=user.role,
                is_active=user.is_active,
                last_seen_version=user.last_seen_version,
                last_login_at=user.last_login_at,
                created_at=user.created_at,
                updated_at=user.updated_at,
            ),
        )
    )
    app.dependency_overrides[get_oidc_login] = lambda: oidc_login

    authorize_response = client.get("/auth/oidc/authorize")

    assert authorize_response.status_code == 200
    state = authorize_response.json()["state"]
    assert authorize_response.json()["authorization_url"].startswith("https://keycloak.example/auth")

    callback_response = client.post(
        "/auth/oidc/callback",
        json={
            "code": "code-123",
            "state": state,
        },
    )

    assert callback_response.status_code == 200
    assert callback_response.json()["access_token"] == "oidc-token"
    assert callback_response.json()["refresh_token"] is None
    assert callback_response.cookies["refresh_token"] == "oidc-refresh-token"
    assert oidc_login.command.code == "code-123"
    assert oidc_login.command.redirect_uri == "https://api.example.com/auth/oidc/callback"


@pytest.mark.http
def test_oidc_authorize_and_callback_strip_configured_redirect_uri(
    configure,
    app,
    client,
    monkeypatch,
    user_factory,
) -> None:
    configure(OidcSettings, enabled=True)
    configure(OidcSettings, redirect_uri=" https://api.example.com/auth/oidc/callback ")
    user = user_factory(username="alice")
    oidc_login = StubOidcLogin(
        result=LoginResult(
            access_token="oidc-token",
            refresh_token="oidc-refresh-token",
            token_type="bearer",
            session=stub_session(user.id),
            user=PublicUser(
                id=user.id,
                username=user.username,
                display_name=user.display_name,
                bio=user.bio,
                ldap=True,
                role=user.role,
                is_active=user.is_active,
                last_seen_version=user.last_seen_version,
                last_login_at=user.last_login_at,
                created_at=user.created_at,
                updated_at=user.updated_at,
            ),
        )
    )
    app.dependency_overrides[get_oidc_login] = lambda: oidc_login

    authorize_response = client.get("/auth/oidc/authorize")
    state = authorize_response.json()["state"]
    assert oidc_login.redirect_uri == "https://api.example.com/auth/oidc/callback"

    client.post(
        "/auth/oidc/callback",
        json={"code": "code-123", "state": state},
    )

    assert oidc_login.command.redirect_uri == "https://api.example.com/auth/oidc/callback"


@pytest.mark.http
def test_oidc_authorize_and_get_callback_use_configured_redirect_uri(
    configure,
    app,
    client,
    monkeypatch,
    user_factory,
) -> None:
    configure(OidcSettings, enabled=True)
    configure(OidcSettings, redirect_uri="https://api.example.com/auth/oidc/callback")
    configure(OidcSettings, allowed_frontend_domains=["admin.example.com"])
    configure(OidcSettings, frontend_callback_path="/login/oidc/callback")
    user = user_factory(username="alice")
    oidc_login = StubOidcLogin(
        result=LoginResult(
            access_token="oidc-token",
            refresh_token="oidc-refresh-token",
            token_type="bearer",
            session=stub_session(user.id),
            user=PublicUser(
                id=user.id,
                username=user.username,
                display_name=user.display_name,
                bio=user.bio,
                ldap=True,
                role=user.role,
                is_active=user.is_active,
                last_seen_version=user.last_seen_version,
                last_login_at=user.last_login_at,
                created_at=user.created_at,
                updated_at=user.updated_at,
            ),
        )
    )
    app.dependency_overrides[get_oidc_login] = lambda: oidc_login

    authorize_response = client.get(
        "/auth/oidc/authorize",
        params={"return_to": "https://admin.example.com/videos"},
    )

    assert authorize_response.status_code == 200
    state = authorize_response.json()["state"]
    assert oidc_login.redirect_uri == "https://api.example.com/auth/oidc/callback"

    callback_response = client.get(
        "/auth/oidc/callback",
        params={"code": "code-123", "state": state},
        follow_redirects=False,
    )

    assert callback_response.status_code == 303
    assert callback_response.headers["location"].startswith(
        "https://admin.example.com/login/oidc/callback?"
    )
    assert "return_to=https%3A%2F%2Fadmin.example.com%2Fvideos" in callback_response.headers["location"]
    # Only the one-time code travels in the URL (decision 29, B-003), and no cookie is set yet.
    assert "code=one-time-code" in callback_response.headers["location"]
    assert "access_token" not in callback_response.headers["location"]
    assert "refresh_token" not in callback_response.headers["location"]
    assert "refresh_token" not in callback_response.cookies
    assert oidc_login.command.code == "code-123"
    assert oidc_login.command.redirect_uri == "https://api.example.com/auth/oidc/callback"


@pytest.mark.http
@pytest.mark.parametrize(
    ("error", "code"),
    [(OidcAuthenticationError("invalid code"), "oidc_login_failed"), (InactiveUserError(), "inactive_user")],
)
def test_oidc_get_callback_redirects_to_frontend_with_error_when_login_fails(
    configure,
    app,
    client,
    error,
    code,
) -> None:
    configure(OidcSettings, enabled=True)
    configure(OidcSettings, redirect_uri="https://api.example.com/auth/oidc/callback")
    configure(OidcSettings, allowed_frontend_domains=["admin.example.com"])
    configure(OidcSettings, frontend_callback_path="/login/oidc/callback")
    oidc_login = StubOidcLogin(error=error)
    app.dependency_overrides[get_oidc_login] = lambda: oidc_login

    authorize_response = client.get(
        "/auth/oidc/authorize",
        params={"return_to": "https://admin.example.com/videos"},
    )
    state = authorize_response.json()["state"]

    callback_response = client.get(
        "/auth/oidc/callback",
        params={"code": "used-code", "state": state},
        follow_redirects=False,
    )

    assert callback_response.status_code == 303
    assert callback_response.headers["location"].startswith(
        "https://admin.example.com/login/oidc/callback?"
    )
    assert f"error={code}" in callback_response.headers["location"]
    assert "return_to=https%3A%2F%2Fadmin.example.com%2Fvideos" in callback_response.headers["location"]
    assert oidc_login.command.redirect_uri == "https://api.example.com/auth/oidc/callback"


@pytest.mark.http
def test_oidc_authorize_rejects_unallowed_return_domain(
    configure,
    app,
    client,
    monkeypatch,
    user_factory,
) -> None:
    configure(OidcSettings, enabled=True)
    configure(OidcSettings, redirect_uri="https://api.example.com/auth/oidc/callback")
    configure(OidcSettings, allowed_frontend_domains=["admin.example.com"])
    app.dependency_overrides[get_oidc_login] = lambda: StubOidcLogin(
        result=LoginResult(
            access_token="oidc-token",
            refresh_token="oidc-refresh-token",
            token_type="bearer",
            session=stub_session(uuid4()),
            user=PublicUser(
                id=user_factory().id,
                username="alice",
                display_name=None,
                bio=None,
                ldap=True,
                role=UserRole.USER,
                is_active=True,
                last_seen_version=None,
                last_login_at=None,
                created_at=user_factory().created_at,
                updated_at=user_factory().updated_at,
            ),
        )
    )

    response = client.get(
        "/auth/oidc/authorize",
        params={"return_to": "https://evil.example.com/videos"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "OIDC return domain is not allowed"


@pytest.mark.http
def test_login_accepts_swagger_oauth2_password_form(app, client, user_factory) -> None:
    user = user_factory(username="alice")
    login_user = StubLoginUser(
        result=LoginResult(
            access_token="token-123",
            refresh_token="refresh-token-123",
            token_type="bearer",
            session=stub_session(user.id),
            user=PublicUser(
                id=user.id,
                username=user.username,
                display_name=user.display_name,
                bio=user.bio,
                ldap=user.ldap,
                role=user.role,
                is_active=user.is_active,
                last_seen_version=user.last_seen_version,
                last_login_at=user.last_login_at,
                created_at=user.created_at,
                updated_at=user.updated_at,
            ),
        )
    )
    app.dependency_overrides[get_login_user] = lambda: login_user

    response = client.post(
        "/auth/login",
        data={
            "username": "alice",
            "password": "supersecret",
            "client_id": "",
            "client_secret": "",
        },
    )

    assert response.status_code == 200
    assert response.json()["access_token"] == "token-123"
    assert response.cookies["refresh_token"] == "refresh-token-123"
    assert login_user.command.username == "alice"
    assert login_user.command.password == "supersecret"


@pytest.mark.http
def test_refresh_returns_401_for_invalid_refresh_token(app, client) -> None:
    response = client.post(
        "/auth/refresh",
        json={"refresh_token": "not-a-refresh-token"},
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Could not refresh credentials"


@pytest.mark.http
def test_login_returns_401_for_invalid_credentials(app, client) -> None:
    app.dependency_overrides[get_login_user] = lambda: StubLoginUser(
        error=InvalidCredentialsError()
    )

    response = client.post(
        "/auth/login",
        json={"username": "alice", "password": "wrong"},
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid username or password"
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.http
def test_login_returns_403_for_inactive_user(app, client) -> None:
    app.dependency_overrides[get_login_user] = lambda: StubLoginUser(
        error=InactiveUserError()
    )

    response = client.post(
        "/auth/login",
        json={"username": "alice", "password": "supersecret"},
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "Inactive user"


@pytest.mark.http
def test_me_returns_current_user(app, client, user_factory) -> None:
    current_user = user_factory(username="alice")
    app.dependency_overrides[get_current_user] = lambda: current_user

    response = client.get("/auth/me")

    assert response.status_code == 200
    assert response.json()["id"] == str(current_user.id)
    assert response.json()["username"] == "alice"


@pytest.mark.http
def test_register_returns_created_user_for_allowed_role(
    app,
    client,
    user_factory,
) -> None:
    admin = user_factory(username="admin", role=UserRole.ADMIN)
    created = user_factory(username="alice")
    register_user = StubRegisterUser(
        result=PublicUser(
            id=created.id,
            username=created.username,
            display_name=created.display_name,
            bio=created.bio,
            ldap=created.ldap,
            role=created.role,
            is_active=created.is_active,
            last_seen_version=created.last_seen_version,
            last_login_at=created.last_login_at,
            created_at=created.created_at,
            updated_at=created.updated_at,
        )
    )
    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_register_user] = lambda: register_user

    response = client.post(
        "/auth/register",
        json={"username": "alice", "password": "supersecret", "role": "user"},
    )

    assert response.status_code == 201
    assert response.json()["username"] == "alice"
    assert register_user.command.username == "alice"
    assert register_user.command.password == "supersecret"
    assert register_user.command.role == UserRole.USER


@pytest.mark.http
def test_register_returns_403_when_role_is_not_allowed(
    app,
    client,
    user_factory,
) -> None:
    admin = user_factory(username="admin", role=UserRole.ADMIN)
    app.dependency_overrides[require_admin] = lambda: admin
    users = FakeUserRepository([admin])
    # The rank rule lives in the use case, so the real one is used here.
    app.dependency_overrides[get_register_user] = lambda: RegisterUser(users, FakePasswordHasher(), FakeUnitOfWork())

    response = client.post(
        "/auth/register",
        json={"username": "boss", "password": "supersecret", "role": "admin"},
    )

    assert users.created == []
    assert response.status_code == 403
    assert response.json()["detail"] == "Not allowed to create a user with that role"


@pytest.mark.http
def test_register_returns_409_when_username_exists(
    app,
    client,
    user_factory,
) -> None:
    admin = user_factory(username="admin", role=UserRole.ADMIN)
    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_register_user] = lambda: StubRegisterUser(
        error=UsernameAlreadyExistsError()
    )

    response = client.post(
        "/auth/register",
        json={"username": "alice", "password": "supersecret", "role": "user"},
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "Username already exists"


@pytest.mark.http
def test_register_rejects_blank_username(app, client, user_factory) -> None:
    admin = user_factory(username="admin", role=UserRole.ADMIN)
    app.dependency_overrides[require_admin] = lambda: admin
    register_user = StubRegisterUser()
    app.dependency_overrides[get_register_user] = lambda: register_user

    response = client.post(
        "/auth/register",
        json={"username": "   ", "password": "supersecret", "role": "user"},
    )

    assert response.status_code == 422
    assert not hasattr(register_user, "command")
