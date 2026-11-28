from uuid import UUID

import pytest

from app.modules.accounts.infrastructure.sessions import SqlAlchemySessionRepository
from app.shared.infrastructure.db.types import utc_now
from sqlalchemy import select

from app.modules.accounts.application.user_management import UpdateUser, UpdateUserCommand, UsernameTakenError
from app.modules.accounts.domain.user import UserRole
from app.modules.accounts.infrastructure.models import UserModel
from app.modules.accounts.infrastructure.repository import SqlAlchemyUserRepository
from app.shared.infrastructure.audit import AuditEntryModel, SqlAlchemyAuditLog
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork


def _user(session_factory, username: str, role: str) -> UserModel:
    with session_factory() as setup:
        model = UserModel(username=username, password_hash="hashed", ldap=False, role=role, is_active=True)
        setup.add(model)
        setup.commit()
        setup.refresh(model)
        setup.expunge(model)
        return model


def _update_user(session) -> UpdateUser:
    return UpdateUser(
        SqlAlchemyUserRepository(session),
        SqlAlchemyUnitOfWork(session),
        SqlAlchemyAuditLog(session),
        SqlAlchemySessionRepository(session),
        utc_now,
    )


@pytest.mark.db
def test_the_entry_is_saved_with_the_change(session, session_factory, read) -> None:
    root = _user(session_factory, "root", "super_admin")
    ana = _user(session_factory, "ana", "user")
    actor = SqlAlchemyUserRepository(session).get_by_id(UUID(root.id))

    _update_user(session).execute(actor, UpdateUserCommand(UUID(ana.id), {"role": UserRole.ADMIN}))

    [entry] = read(select(AuditEntryModel))
    assert (entry.actor_username, entry.action, entry.entity_type, entry.entity_id) == (
        "root",
        "user.update",
        "user",
        ana.id,
    )
    assert entry.metadata_json == {"changes": {"role": {"before": "user", "after": "admin"}}}


@pytest.mark.db
def test_no_entry_when_the_change_is_not_saved(session, session_factory, read) -> None:
    root = _user(session_factory, "root", "super_admin")
    ana = _user(session_factory, "ana", "user")
    _user(session_factory, "bob", "user")
    actor = SqlAlchemyUserRepository(session).get_by_id(UUID(root.id))

    with pytest.raises(UsernameTakenError):
        _update_user(session).execute(actor, UpdateUserCommand(UUID(ana.id), {"username": "bob"}))

    assert read(select(AuditEntryModel)) == []
