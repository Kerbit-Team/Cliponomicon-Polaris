import pytest

from app.modules.accounts.application.login import (
    InactiveUserError,
    InvalidCredentialsError,
    LoginUser,
    LoginUserCommand,
)
from app.modules.accounts.domain.user import AuthProvider
from tests.fakes import FakeSessionRepository, FakeUnitOfWork, fake_session_tokens


@pytest.mark.unit
def test_login_user_returns_token_for_valid_credentials(
    user_factory,
    user_repository,
    password_hasher,
    access_token_service,
) -> None:
    sessions = FakeSessionRepository()
    user = user_factory(username="alice", password_hash="hashed:secret")
    user_repository.add(user)
    login_user = LoginUser(user_repository, password_hasher, access_token_service, fake_session_tokens(sessions), FakeUnitOfWork())

    result = login_user.execute(LoginUserCommand(username="alice", password="secret"))

    assert result.access_token == "fake-access-token"
    [session] = sessions.of(user.id)
    assert result.refresh_token.startswith(f"{session.id}.") and result.session == session
    assert session.remember is False and session.revoked_at is None
    assert result.token_type == "bearer"
    assert result.user.username == "alice"
    assert access_token_service.users == [user]
    assert password_hasher.verified_passwords == [("secret", "hashed:secret")]
    assert user.last_login_at is not None
    assert user_repository.updated[0][1]["last_login_at"] == user.last_login_at


@pytest.mark.unit
def test_login_user_raises_invalid_credentials_when_username_does_not_exist(
    user_repository,
    password_hasher,
    access_token_service,
) -> None:
    sessions = FakeSessionRepository()
    login_user = LoginUser(user_repository, password_hasher, access_token_service, fake_session_tokens(sessions), FakeUnitOfWork())

    with pytest.raises(InvalidCredentialsError):
        login_user.execute(LoginUserCommand(username="missing", password="secret"))

    assert password_hasher.verified_passwords == []
    assert access_token_service.users == []
    assert sessions.sessions == {}


@pytest.mark.unit
def test_login_user_raises_invalid_credentials_when_password_is_wrong(
    user_factory,
    user_repository,
    password_hasher,
    access_token_service,
) -> None:
    sessions = FakeSessionRepository()
    user_repository.add(user_factory(username="alice", password_hash="hashed:secret"))
    login_user = LoginUser(user_repository, password_hasher, access_token_service, fake_session_tokens(sessions), FakeUnitOfWork())

    with pytest.raises(InvalidCredentialsError):
        login_user.execute(LoginUserCommand(username="alice", password="wrong"))

    assert password_hasher.verified_passwords == [("wrong", "hashed:secret")]
    assert access_token_service.users == []
    assert sessions.sessions == {}


@pytest.mark.unit
def test_login_user_rejects_oidc_users_even_with_matching_password(
    user_factory,
    user_repository,
    password_hasher,
    access_token_service,
) -> None:
    sessions = FakeSessionRepository()
    user_repository.add(
        user_factory(
            username="alice",
            password_hash="hashed:secret",
            auth_provider=AuthProvider.OIDC,
            oidc_subject="keycloak-user-id",
        )
    )
    login_user = LoginUser(user_repository, password_hasher, access_token_service, fake_session_tokens(sessions), FakeUnitOfWork())

    with pytest.raises(InvalidCredentialsError):
        login_user.execute(LoginUserCommand(username="alice", password="secret"))

    assert password_hasher.verified_passwords == []
    assert access_token_service.users == []
    assert sessions.sessions == {}


@pytest.mark.unit
def test_login_user_raises_inactive_user_when_user_is_not_active(
    user_factory,
    user_repository,
    password_hasher,
    access_token_service,
) -> None:
    sessions = FakeSessionRepository()
    user_repository.add(
        user_factory(
            username="alice",
            password_hash="hashed:secret",
            is_active=False,
        )
    )
    login_user = LoginUser(user_repository, password_hasher, access_token_service, fake_session_tokens(sessions), FakeUnitOfWork())

    with pytest.raises(InactiveUserError):
        login_user.execute(LoginUserCommand(username="alice", password="secret"))

    assert password_hasher.verified_passwords == [("secret", "hashed:secret")]
    assert access_token_service.users == []
    assert sessions.sessions == {}
