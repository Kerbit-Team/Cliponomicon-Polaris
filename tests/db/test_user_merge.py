"""Merging accounts against the database (B-082): unique columns, the outbox and the flow's last step."""

from uuid import UUID

import pytest
from sqlalchemy import select

from app.modules.accounts.application.merge import MergeUsers, MergeUsersCommand
from app.modules.accounts.domain.merge import MergeSide, merged_username
from app.modules.accounts.infrastructure.models import UserModel
from app.modules.accounts.infrastructure.repository import SqlAlchemyUserRepository
from app.modules.accounts.infrastructure.sessions import SqlAlchemySessionRepository
from app.shared.infrastructure.audit import SqlAlchemyAuditLog
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from app.shared.infrastructure.messaging.outbox import OutboxMessageModel, SqlAlchemyOutbox
from tests.fakes import FakeClock


def _user(session_factory, username: str, **columns) -> UUID:
    with session_factory() as db:
        model = UserModel(username=username, password_hash="hashed", ldap=False, is_active=True, **columns)
        db.add(model)
        db.commit()
        return UUID(model.id)


@pytest.fixture
def accounts(session_factory):
    root = _user(session_factory, "root", role="super_admin")
    ana = _user(session_factory, "ana", role="user", display_name="Ana local")
    sso = _user(
        session_factory, "ana.sso", role="user", auth_provider="oidc", oidc_subject="subject-ana",
        oidc_email="ana@example.com", oidc_groups='["clips"]',
    )
    return root, ana, sso


def _merge(session_factory, actor_id: UUID, command: MergeUsersCommand):
    with session_factory() as db:
        users = SqlAlchemyUserRepository(db)
        merge = MergeUsers(
            users, SqlAlchemySessionRepository(db), SqlAlchemyUnitOfWork(db), SqlAlchemyAuditLog(db),
            SqlAlchemyOutbox(db), FakeClock(),
        )
        return merge.execute(users.get_by_id(actor_id), command)


@pytest.mark.db
def test_the_survivor_takes_the_unique_username_and_sso_subject_of_the_removed_account(session_factory, accounts, read) -> None:
    root, ana, sso = accounts

    _merge(session_factory, root, MergeUsersCommand(ana, sso, {"username": MergeSide.REMOVED}))

    survivor, removed = (read(select(UserModel).where(UserModel.id == str(i)))[0] for i in (ana, sso))
    assert (survivor.username, survivor.display_name, survivor.auth_provider) == ("ana.sso", "Ana local", "oidc")
    assert (survivor.oidc_subject, survivor.oidc_email, survivor.oidc_groups) == ("subject-ana", "ana@example.com", '["clips"]')
    assert (removed.username, removed.is_active, removed.oidc_subject) == (merged_username(sso), False, None)
    [message] = read(select(OutboxMessageModel))
    assert message.message_type == "accounts.users.merged"
    assert message.envelope["data"] == {"survivor_id": str(ana), "removed_id": str(sso)}


@pytest.mark.db
def test_the_merge_flow_starts_with_the_event_and_its_last_step_deletes_the_removed_account(
    session_factory, accounts, read, monkeypatch
) -> None:
    # From the event to the deleted row, through the same route the job runner uses.
    import app.modules.accounts.wiring as accounts_wiring
    from app.bootstrap.messaging import job_routes
    from app.modules.accounts.public import DeleteMergedUser
    from app.modules.orchestration.flows import FLOWS
    from app.modules.orchestration.flows.user_merge import USER_MERGE

    root, ana, sso = accounts
    _merge(session_factory, root, MergeUsersCommand(sso, ana))
    [message] = read(select(OutboxMessageModel))
    monkeypatch.setattr(accounts_wiring, "SessionLocal", session_factory)

    assert USER_MERGE in FLOWS
    context = USER_MERGE.context(message.envelope["data"])
    order = USER_MERGE.steps[-1].order(context, None)
    [route] = [route for route in job_routes() if route.order is DeleteMergedUser]
    route.handler(order)
    route.handler(order)  # a repeated order does nothing

    assert {user.username for user in read(select(UserModel))} == {"root", "ana.sso"}


@pytest.mark.db
def test_a_second_merge_of_the_same_pair_is_refused_and_keeps_the_sso_identity(session_factory, accounts, read) -> None:
    from app.modules.accounts.domain.merge import MergeNotAllowedError, MergeRefusal

    root, ana, sso = accounts
    _merge(session_factory, root, MergeUsersCommand(ana, sso))

    with pytest.raises(MergeNotAllowedError) as again:
        _merge(session_factory, root, MergeUsersCommand(ana, sso))

    assert again.value.refusal == MergeRefusal.INACTIVE
    [survivor] = read(select(UserModel).where(UserModel.id == str(ana)))
    assert survivor.oidc_subject == "subject-ana"
    assert len(read(select(OutboxMessageModel))) == 1
