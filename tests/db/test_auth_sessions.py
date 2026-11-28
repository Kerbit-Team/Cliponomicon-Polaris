from datetime import timedelta
from uuid import UUID

import pytest

from app.modules.accounts.application.sessions import SessionTokens
from app.modules.accounts.domain.sessions import RevokeReason, SessionPolicy
from app.modules.accounts.infrastructure.mappers import user_model_to_domain
from app.modules.accounts.infrastructure.models import UserModel
from app.modules.accounts.infrastructure.sessions import AuthSessionModel, SqlAlchemySessionRepository
from tests.fakes import FakeClock


def open_session(session_factory, owner, *, remember=False):
    clock = FakeClock()
    with session_factory() as db:
        opened = SessionTokens(SqlAlchemySessionRepository(db), SessionPolicy, clock).open(
            user_model_to_domain(owner), remember=remember, user_agent="curl/8"
        )
        db.commit()
    return opened.session


@pytest.mark.db
def test_a_session_round_trips_through_the_table(session_factory, owner) -> None:
    opened = open_session(session_factory, owner, remember=True)

    with session_factory() as db:
        stored = SqlAlchemySessionRepository(db).get(opened.id, lock=True)

    assert stored == opened


@pytest.mark.db
def test_save_keeps_a_rotation_and_a_revocation(session_factory, owner) -> None:
    opened = open_session(session_factory, owner)
    later = opened.created_at + timedelta(hours=1)

    with session_factory() as db:
        repository = SqlAlchemySessionRepository(db)
        repository.save(opened.rotated("f" * 64, later, SessionPolicy()).revoked(RevokeReason.REUSED, later))
        db.commit()
    with session_factory() as db:
        stored = SqlAlchemySessionRepository(db).get(opened.id)

    assert (stored.token_hash, stored.last_used_at, stored.revoked_reason) == ("f" * 64, later, RevokeReason.REUSED)
    assert (stored.previous_token_hash, stored.rotated_at) == (opened.token_hash, later)


@pytest.mark.db
def test_revoke_all_closes_only_the_open_sessions_of_that_user(session_factory, owner) -> None:
    with session_factory() as db:
        other = UserModel(username="other", password_hash="x", ldap=False, role="user", is_active=True)
        db.add(other)
        db.commit()
        db.refresh(other)
    first, second = open_session(session_factory, owner), open_session(session_factory, owner)
    theirs = open_session(session_factory, other)
    with session_factory() as db:
        repository = SqlAlchemySessionRepository(db)
        repository.save(first.revoked(RevokeReason.LOGOUT, first.created_at))
        db.commit()

        assert repository.revoke_all(UUID(owner.id), RevokeReason.PASSWORD_RESET, second.created_at) == 1
        db.commit()

    with session_factory() as db:
        reasons = {row.id: row.revoked_reason for row in db.query(AuthSessionModel)}
    assert reasons == {str(first.id): "logout", str(second.id): "password_reset", str(theirs.id): None}


@pytest.mark.db
def test_deleting_the_user_deletes_its_sessions(session_factory, owner) -> None:
    open_session(session_factory, owner)

    with session_factory() as db:
        db.delete(db.get(UserModel, owner.id))
        db.commit()
        assert db.query(AuthSessionModel).count() == 0


@pytest.mark.db
def test_a_waiting_session_keeps_its_exchange_deadline(session_factory, owner) -> None:
    with session_factory() as db:
        opened = SessionTokens(SqlAlchemySessionRepository(db), SessionPolicy, FakeClock()).open(
            user_model_to_domain(owner), remember=False, user_agent=None, for_exchange=True
        )
        db.commit()
    with session_factory() as db:
        stored = SqlAlchemySessionRepository(db).get(opened.session.id)

    assert stored == opened.session and stored.waiting_exchange


def add_user(session_factory, username, role):
    with session_factory() as db:
        user = UserModel(username=username, password_hash="x", ldap=False, role=role, is_active=True)
        db.add(user)
        db.commit()
        db.refresh(user)
        db.expunge(user)
        return user


@pytest.mark.db
def test_search_joins_users_and_filters_by_rank_name_and_state(session_factory, owner) -> None:
    from app.modules.accounts.domain.sessions import SessionFilters

    boss, other = add_user(session_factory, "boss", "admin"), add_user(session_factory, "other", "admin")
    mine, ana, theirs = (open_session(session_factory, user) for user in (boss, owner, other))
    closed = open_session(session_factory, owner)
    later = closed.created_at + timedelta(minutes=1)
    with session_factory() as db:
        SqlAlchemySessionRepository(db).save(closed.revoked(RevokeReason.LOGOUT, later))
        db.commit()

    with session_factory() as db:
        repository = SqlAlchemySessionRepository(db)
        admin_view = SessionFilters(own_user_id=UUID(boss.id), lower_roles=("user",), open_at=later)
        page = repository.search(admin_view, limit=10, offset=0)
        closed_page = repository.search(SessionFilters(username="OWN", closed_at=later), limit=10, offset=0)
        one = repository.search(SessionFilters(lower_roles=("user",)), limit=1, offset=0)

    assert {row.session.id for row in page.items} == {mine.id, ana.id} and theirs.id not in {r.session.id for r in page.items}
    assert {row.username for row in page.items} == {"boss", "owner"}
    assert [row.session.id for row in closed_page.items] == [closed.id]
    assert (len(one.items), one.total) == (1, 2)


@pytest.mark.db
def test_revoke_all_can_keep_one(session_factory, owner) -> None:
    keep, other = open_session(session_factory, owner), open_session(session_factory, owner)
    with session_factory() as db:
        assert SqlAlchemySessionRepository(db).revoke_all(UUID(owner.id), RevokeReason.CLOSED, keep.created_at, keep=keep.id) == 1
        db.commit()
        reasons = {row.id: row.revoked_reason for row in db.query(AuthSessionModel)}

    assert reasons == {str(keep.id): None, str(other.id): "closed"}


@pytest.mark.db
def test_purge_deletes_what_closed_before_the_moment(session_factory, owner) -> None:
    revoked, alive = open_session(session_factory, owner), open_session(session_factory, owner)
    with session_factory() as db:
        SqlAlchemySessionRepository(db).save(revoked.revoked(RevokeReason.LOGOUT, revoked.created_at))
        db.commit()
        cutoff = revoked.created_at + timedelta(minutes=1)
        assert SqlAlchemySessionRepository(db).purge(cutoff) == 1
        db.commit()
        assert [row.id for row in db.query(AuthSessionModel)] == [str(alive.id)]


@pytest.mark.db
def test_the_purge_order_runs_against_the_database(session_factory, owner, monkeypatch) -> None:
    # From the order the flow sends to the rows: the same route the job runner uses.
    from app.bootstrap.messaging import job_routes
    from app.modules.accounts.domain.jobs import PurgeSessions
    from app.modules.orchestration.flows.session_purge import SESSION_PURGE
    import app.modules.accounts.wiring as accounts_wiring

    old = open_session(session_factory, owner)
    with session_factory() as db:
        SqlAlchemySessionRepository(db).save(old.revoked(RevokeReason.LOGOUT, old.created_at - timedelta(days=40)))
        db.commit()
    monkeypatch.setattr(accounts_wiring, "SessionLocal", session_factory)
    order = SESSION_PURGE.steps[0].order(None, None)
    [route] = [route for route in job_routes() if route.order is PurgeSessions]

    assert isinstance(order, PurgeSessions)
    route.handler(order)

    with session_factory() as db:
        assert db.query(AuthSessionModel).count() == 0
