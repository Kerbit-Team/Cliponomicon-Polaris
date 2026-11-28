import pytest

from app.modules.accounts.domain.sessions import RevokeReason
from tests.fakes import FakeClock, FakeSessionRepository, fake_session_tokens

from app.modules.accounts.application.superuser import (
    CreateSuperuser,
    CreateSuperuserCommand,
    NotLocalUserError,
    ResetPassword,
    ResetPasswordCommand,
    SuperuserAlreadyExistsError,
    UserNotFoundError,
    UsernameAlreadyExistsError,
    has_superuser,
)
from app.modules.accounts.domain.user import AuthProvider, UserRole
from tests.fakes import FakeUnitOfWork


@pytest.mark.unit
def test_create_superuser_creates_super_admin_and_commits(user_repository, password_hasher) -> None:
    unit_of_work = FakeUnitOfWork()

    result = CreateSuperuser(user_repository, password_hasher, unit_of_work).execute(
        CreateSuperuserCommand(username="root", password="long-secret")
    )

    assert result.role == UserRole.SUPER_ADMIN
    assert user_repository.created[0].password_hash == "hashed:long-secret"
    assert unit_of_work.commits == 1
    assert has_superuser(user_repository) is True


@pytest.mark.unit
def test_create_superuser_fails_when_one_exists(user_repository, password_hasher, user_factory) -> None:
    user_repository.add(user_factory(username="root", role=UserRole.SUPER_ADMIN))
    unit_of_work = FakeUnitOfWork()

    with pytest.raises(SuperuserAlreadyExistsError):
        CreateSuperuser(user_repository, password_hasher, unit_of_work).execute(
            CreateSuperuserCommand(username="other", password="long-secret")
        )

    assert user_repository.created == []
    assert unit_of_work.commits == 0


@pytest.mark.unit
def test_create_superuser_fails_when_username_is_taken(user_repository, password_hasher, user_factory) -> None:
    user_repository.add(user_factory(username="alice", role=UserRole.USER))

    with pytest.raises(UsernameAlreadyExistsError):
        CreateSuperuser(user_repository, password_hasher, FakeUnitOfWork()).execute(
            CreateSuperuserCommand(username="alice", password="long-secret")
        )


@pytest.mark.unit
def test_reset_password_changes_hash_and_commits(user_repository, password_hasher, user_factory) -> None:
    user = user_repository.add(user_factory(username="alice"))
    other = user_repository.add(user_factory(username="bob"))
    sessions = FakeSessionRepository()
    tokens = fake_session_tokens(sessions)
    tokens.open(user, remember=True, user_agent=None)
    tokens.open(user, remember=False, user_agent=None)
    tokens.open(other, remember=False, user_agent=None)
    unit_of_work = FakeUnitOfWork()

    ResetPassword(user_repository, password_hasher, sessions, FakeClock(), unit_of_work).execute(
        ResetPasswordCommand(username="alice", new_password="new-secret")
    )

    assert user_repository.users[user.id].password_hash == "hashed:new-secret"
    assert unit_of_work.commits == 1
    assert [s.revoked_reason for s in sessions.of(user.id)] == [RevokeReason.PASSWORD_RESET] * 2
    assert [s.revoked_at for s in sessions.of(other.id)] == [None]


@pytest.mark.unit
def test_reset_password_fails_for_unknown_user(user_repository, password_hasher) -> None:
    with pytest.raises(UserNotFoundError):
        ResetPassword(user_repository, password_hasher, FakeSessionRepository(), FakeClock(), FakeUnitOfWork()).execute(
            ResetPasswordCommand(username="ghost", new_password="new-secret")
        )


@pytest.mark.unit
def test_reset_password_fails_for_oidc_user(user_repository, password_hasher, user_factory) -> None:
    user_repository.add(user_factory(username="sso", auth_provider=AuthProvider.OIDC))
    sessions = FakeSessionRepository()
    unit_of_work = FakeUnitOfWork()

    with pytest.raises(NotLocalUserError):
        ResetPassword(user_repository, password_hasher, sessions, FakeClock(), unit_of_work).execute(
            ResetPasswordCommand(username="sso", new_password="new-secret")
        )

    assert unit_of_work.commits == 0
