"""Users in SQL: a name or an SSO identity already taken undoes only that user (B-105)."""

from uuid import UUID

import pytest
from sqlalchemy import select

from app.modules.accounts.domain.ports import UserPersistenceConflictError
from app.modules.accounts.domain.user import AuthProvider, UserCreate, UserRole
from app.modules.accounts.infrastructure.models import UserModel
from app.modules.accounts.infrastructure.repository import SqlAlchemyUserRepository
from app.modules.catalog.domain.catalog import VideoTagCreate
from app.modules.catalog.infrastructure.models import VideoTagModel
from app.modules.catalog.infrastructure.repository import SqlAlchemyVideoTagRepository
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork


def _new(username: str, subject: str | None = None) -> UserCreate:
    return UserCreate(
        username=username, display_name=None, bio=None, avatar_image=None, password_hash="x", ldap=subject is not None,
        auth_provider=AuthProvider.OIDC if subject else AuthProvider.LOCAL, oidc_subject=subject, role=UserRole.USER,
    )


@pytest.mark.db
@pytest.mark.parametrize("repeated", [_new("ana"), _new("other", subject="sso-1")], ids=["username", "sso"])
def test_a_repeated_user_undoes_only_itself(session, read, repeated) -> None:
    users = SqlAlchemyUserRepository(session)
    users.create(_new("ana", subject="sso-1"))
    SqlAlchemyUnitOfWork(session).commit()

    SqlAlchemyVideoTagRepository(session).create(VideoTagCreate(name="pending"))  # something else in the transaction
    with pytest.raises(UserPersistenceConflictError):
        users.create(repeated)
    users.create(_new("eva"))  # the transaction still works
    SqlAlchemyUnitOfWork(session).commit()

    assert read(select(VideoTagModel.name)) == ["pending"]
    assert set(read(select(UserModel.username))) == {"ana", "eva"}


@pytest.mark.db
def test_a_change_to_a_taken_name_undoes_only_itself(session, read, owner) -> None:
    users, owner_id = SqlAlchemyUserRepository(session), UUID(owner.id)
    users.create(_new("ana"))
    SqlAlchemyUnitOfWork(session).commit()

    SqlAlchemyVideoTagRepository(session).create(VideoTagCreate(name="pending"))
    users.update(owner_id, bio="kept")
    with pytest.raises(UserPersistenceConflictError):
        users.update(owner_id, username="ana", display_name="lost")
    unchanged = users.get_by_id(owner_id)
    assert (unchanged.username, unchanged.display_name, unchanged.bio) == ("owner", "Owner", "kept")
    SqlAlchemyUnitOfWork(session).commit()

    assert read(select(VideoTagModel.name)) == ["pending"]
    saved = read(select(UserModel).where(UserModel.id == owner.id))[0]
    assert (saved.username, saved.display_name, saved.bio) == ("owner", "Owner", "kept")
