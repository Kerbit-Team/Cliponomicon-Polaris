import pytest

from app.modules.accounts.application.session_management import (
    CloseOwnSessions,
    CloseSession,
    CloseUserSessions,
    ListOwnSessions,
    ListUserSessions,
    PurgeClosedSessions,
    SearchSessions,
    SessionNotFoundError,
)
from app.modules.accounts.application.sessions import (
    InvalidExchangeCodeError,
    InvalidRefreshTokenError,
    RefreshSession,
    ResolveBackofficeSession,
    SessionTokens,
    ExchangeCode,
)
from app.modules.accounts.application.user_management import UserPermissionError
from app.modules.accounts.domain.sessions import RevokeReason, SessionClient, SessionPolicy
from app.modules.accounts.domain.user import UserRole
from tests.factories import make_user
from tests.fakes import FakeAuditLog, FakeClock, FakeSessionRepository, FakeUnitOfWork, FakeUserRepository


@pytest.fixture
def world():
    root = make_user(username="root", role=UserRole.SUPER_ADMIN)
    boss = make_user(username="boss", role=UserRole.ADMIN)
    other = make_user(username="other", role=UserRole.ADMIN)
    ana = make_user(username="ana")
    people = [root, boss, other, ana]

    class World:
        pass

    w = World()
    w.root, w.boss, w.other, w.ana = people
    w.users, w.sessions, w.clock = FakeUserRepository(people), FakeSessionRepository(people), FakeClock()
    w.uow, w.audit = FakeUnitOfWork(), FakeAuditLog()
    w.tokens = SessionTokens(w.sessions, SessionPolicy, w.clock)

    def open_for(user, **options):
        return w.tokens.open(user, remember=False, user_agent="test", **options)

    w.open = open_for
    return w


@pytest.mark.unit
def test_own_list_shows_open_sessions_and_marks_the_current_one(world) -> None:
    current = world.open(world.ana).session
    other = world.open(world.ana).session
    closed = world.open(world.ana).session
    world.sessions.save(closed.revoked(RevokeReason.LOGOUT, world.clock.now))
    world.open(world.boss)

    views = ListOwnSessions(world.sessions, world.clock).execute(world.ana.id, current.id)

    assert {view.session.id: view.current for view in views} == {current.id: True, other.id: False}


@pytest.mark.unit
def test_closing_one_of_your_sessions_and_never_someone_elses(world) -> None:
    mine, theirs = world.open(world.ana).session, world.open(world.boss).session
    close = CloseOwnSessions(world.sessions, world.clock, world.uow)

    close.one(world.ana.id, mine.id)
    with pytest.raises(SessionNotFoundError):
        close.one(world.ana.id, theirs.id)
    with pytest.raises(SessionNotFoundError):
        close.one(world.ana.id, mine.id)  # already closed

    assert world.sessions.sessions[mine.id].revoked_reason == RevokeReason.CLOSED
    assert world.sessions.sessions[theirs.id].revoked_at is None


@pytest.mark.unit
def test_closing_all_your_sessions_can_keep_the_current_one(world) -> None:
    keep, first, second = (world.open(world.ana).session for _ in range(3))

    assert CloseOwnSessions(world.sessions, world.clock, world.uow).all(world.ana.id, keep.id) == 2

    assert [s.id for s in world.sessions.of(world.ana.id) if s.revoked_at is None] == [keep.id]


@pytest.mark.unit
def test_an_admin_lists_and_closes_the_sessions_of_lower_ranks_only(world) -> None:
    world.open(world.ana)
    world.open(world.ana, client=SessionClient.BACKOFFICE)
    world.open(world.other)
    listing = ListUserSessions(world.users, world.sessions, world.clock)
    close = CloseUserSessions(world.users, world.sessions, world.clock, world.uow, world.audit)

    assert len(listing.execute(world.boss, world.ana.id)) == 2
    assert close.execute(world.boss, world.ana.id) == 2
    with pytest.raises(UserPermissionError):
        listing.execute(world.boss, world.other.id)
    with pytest.raises(UserPermissionError):
        close.execute(world.boss, world.other.id)

    assert {s.revoked_reason for s in world.sessions.of(world.ana.id)} == {RevokeReason.CLOSED_BY_ADMIN}
    [entry] = world.audit.entries
    assert (entry.action, entry.entity_id, entry.metadata["closed"]) == ("user.sessions.close", str(world.ana.id), 2)


@pytest.mark.unit
def test_the_sessions_screen_shows_your_own_and_lower_ranks(world) -> None:
    for user in (world.root, world.boss, world.other, world.ana):
        world.open(user)
    closed = world.open(world.ana).session
    world.sessions.save(closed.revoked(RevokeReason.LOGOUT, world.clock.now))
    search = SearchSessions(world.sessions, world.clock)

    def names(actor, **options):
        found = search.execute(actor, username=None, live=True, limit=50, offset=0, **options)
        return sorted(row.username for row in found.page.items)

    assert names(world.boss) == ["ana", "boss"]
    assert names(world.root) == ["ana", "boss", "other", "root"]
    closed_ones = search.execute(world.boss, username="an", live=False, limit=50, offset=0)
    assert [row.session.id for row in closed_ones.page.items] == [closed.id]


@pytest.mark.unit
def test_closing_from_the_screen_follows_the_ranks_and_is_audited(world) -> None:
    own, ana, other = world.open(world.boss).session, world.open(world.ana).session, world.open(world.other).session
    close = CloseSession(world.users, world.sessions, world.clock, world.uow, world.audit)

    close.execute(world.boss, own.id)
    close.execute(world.boss, ana.id)
    with pytest.raises(UserPermissionError):
        close.execute(world.boss, other.id)
    with pytest.raises(SessionNotFoundError):
        close.execute(world.boss, ana.id)

    assert world.sessions.sessions[own.id].revoked_reason == RevokeReason.CLOSED
    assert world.sessions.sessions[ana.id].revoked_reason == RevokeReason.CLOSED_BY_ADMIN
    assert [entry.action for entry in world.audit.entries] == ["user.session.close"]  # not for your own


@pytest.mark.unit
def test_purge_forgets_sessions_closed_before_the_retention(world) -> None:
    old = world.open(world.ana).session
    world.sessions.save(old.revoked(RevokeReason.LOGOUT, world.clock.now))
    waiting = world.open(world.ana, for_exchange=True).session
    world.clock.advance(days=31)
    recent = world.open(world.ana).session
    world.sessions.save(recent.revoked(RevokeReason.LOGOUT, world.clock.now))
    alive = world.tokens.open(world.ana, remember=True, user_agent=None).session

    assert PurgeClosedSessions(world.sessions, world.uow, world.clock, 30).execute() == 2

    assert set(world.sessions.sessions) == {recent.id, alive.id}
    assert old.id not in world.sessions.sessions and waiting.id not in world.sessions.sessions


@pytest.mark.unit
def test_purge_with_zero_days_keeps_everything(world) -> None:
    session = world.open(world.ana).session
    world.sessions.save(session.revoked(RevokeReason.LOGOUT, world.clock.now))
    world.clock.advance(days=4000)

    assert PurgeClosedSessions(world.sessions, world.uow, world.clock, 0).execute() == 0
    assert session.id in world.sessions.sessions


# --- the backoffice session -----------------------------------------------------


def resolver(world):
    return ResolveBackofficeSession(world.sessions, world.users, SessionPolicy, world.clock, world.uow)


@pytest.mark.unit
def test_the_backoffice_cookie_gives_its_user_and_closing_the_session_ends_it(world) -> None:
    opened = world.open(world.boss, client=SessionClient.BACKOFFICE)

    assert resolver(world).execute(opened.refresh_token) == world.boss
    world.sessions.save(opened.session.revoked(RevokeReason.CLOSED_BY_ADMIN, world.clock.now))
    assert resolver(world).execute(opened.refresh_token) is None


@pytest.mark.unit
def test_api_and_backoffice_tokens_do_not_cross(world) -> None:
    api = world.open(world.boss).refresh_token
    backoffice = world.open(world.boss, client=SessionClient.BACKOFFICE).refresh_token
    code = world.open(world.boss, client=SessionClient.BACKOFFICE, for_exchange=True).refresh_token

    assert resolver(world).execute(api) is None
    with pytest.raises(InvalidRefreshTokenError):
        RefreshSession(world.sessions, world.users, SessionPolicy, world.clock, world.uow).execute(backoffice)
    with pytest.raises(InvalidExchangeCodeError):
        ExchangeCode(world.sessions, world.users, world.clock, world.uow).execute(code)


@pytest.mark.unit
def test_the_backoffice_refuses_an_inactive_user_or_a_wrong_secret(world) -> None:
    opened = world.open(world.boss, client=SessionClient.BACKOFFICE)
    session_id = opened.refresh_token.split(".")[0]

    assert resolver(world).execute(f"{session_id}.wrong") is None
    world.users.update(world.boss.id, is_active=False)
    assert resolver(world).execute(opened.refresh_token) is None


@pytest.mark.unit
def test_backoffice_use_is_written_at_most_once_a_minute_and_stretches_remember(world) -> None:
    opened = world.tokens.open(world.boss, remember=True, user_agent=None, client=SessionClient.BACKOFFICE)
    first_expiry = opened.session.expires_at

    world.clock.advance(seconds=30)
    resolver(world).execute(opened.refresh_token)
    assert world.uow.commits == 0
    world.clock.advance(days=10)
    resolver(world).execute(opened.refresh_token)

    stored = world.sessions.sessions[opened.session.id]
    assert world.uow.commits == 1 and stored.last_used_at == world.clock.now
    assert stored.expires_at > first_expiry
