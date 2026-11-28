from datetime import timedelta

import pytest

from app.modules.accounts.application.sessions import (
    InvalidRefreshTokenError,
    Logout,
    RefreshSession,
    SessionTokens,
)
from app.modules.accounts.domain.sessions import RefreshToken, RevokeReason, SessionPolicy
from tests.fakes import FakeClock, FakeSessionRepository, FakeUnitOfWork, FakeUserRepository

POLICY = SessionPolicy(browser_hours=12, remember_days=30, absolute_days=90, reuse_grace_seconds=30)


@pytest.fixture
def world(user_factory):
    user = user_factory(username="alice")
    users = FakeUserRepository([user])
    sessions, clock, unit_of_work = FakeSessionRepository(), FakeClock(), FakeUnitOfWork()
    tokens = SessionTokens(sessions, lambda: POLICY, clock)
    refresh = RefreshSession(sessions, users, lambda: POLICY, clock, unit_of_work)
    logout = Logout(sessions, clock, unit_of_work)
    return user, users, sessions, clock, unit_of_work, tokens, refresh, logout


@pytest.mark.unit
def test_open_stores_only_a_hash_of_the_secret(world) -> None:
    user, _, sessions, clock, *_ , tokens, _, _ = world

    opened = tokens.open(user, remember=False, user_agent="Firefox " + "x" * 300)

    token = RefreshToken.parse(opened.refresh_token)
    stored = sessions.sessions[token.session_id]
    assert token.secret not in stored.token_hash and len(stored.token_hash) == 64
    assert stored.expires_at == clock.now + timedelta(hours=12)
    assert stored.absolute_expires_at == clock.now + timedelta(days=90)
    assert len(stored.user_agent) == 255


@pytest.mark.unit
def test_refresh_rotates_the_token_and_the_old_one_stops_working(world) -> None:
    user, _, sessions, _, unit_of_work, tokens, refresh, _ = world
    first = tokens.open(user, remember=False, user_agent=None).refresh_token

    second = refresh.execute(first)

    assert second.refresh_token != first and second.user == user
    assert unit_of_work.commits == 1
    third = refresh.execute(second.refresh_token)
    assert third.session.id == second.session.id


@pytest.mark.unit
def test_reusing_an_old_token_revokes_the_whole_session(world) -> None:
    user, _, sessions, clock, _, tokens, refresh, _ = world
    stolen = tokens.open(user, remember=True, user_agent=None).refresh_token
    current = refresh.execute(stolen).refresh_token
    clock.advance(seconds=31)  # past the grace window

    with pytest.raises(InvalidRefreshTokenError):
        refresh.execute(stolen)

    [session] = sessions.of(user.id)
    assert session.revoked_reason == RevokeReason.REUSED
    with pytest.raises(InvalidRefreshTokenError):
        refresh.execute(current)  # whoever had the current one must sign in again too


@pytest.mark.unit
def test_without_remember_the_session_ends_twelve_hours_after_sign_in(world) -> None:
    user, _, _, clock, _, tokens, refresh, _ = world
    token = tokens.open(user, remember=False, user_agent=None).refresh_token
    clock.advance(hours=11)
    token = refresh.execute(token).refresh_token  # using it does not stretch it

    clock.advance(hours=1)
    with pytest.raises(InvalidRefreshTokenError):
        refresh.execute(token)


@pytest.mark.unit
def test_with_remember_each_use_stretches_it_up_to_the_absolute_cap(world) -> None:
    user, _, sessions, clock, _, tokens, refresh, _ = world
    opened = tokens.open(user, remember=True, user_agent=None)
    signed_in, token = clock.now, opened.refresh_token
    for _ in range(3):  # 87 days of use, 29 days apart
        clock.advance(days=29)
        token = refresh.execute(token).refresh_token

    [session] = sessions.of(user.id)
    assert session.expires_at == signed_in + timedelta(days=90)
    clock.advance(days=3)
    with pytest.raises(InvalidRefreshTokenError):
        refresh.execute(token)


@pytest.mark.unit
def test_refresh_refuses_an_inactive_user(world) -> None:
    user, users, _, _, _, tokens, refresh, _ = world
    token = tokens.open(user, remember=False, user_agent=None).refresh_token
    users.update(user.id, is_active=False)

    with pytest.raises(InvalidRefreshTokenError):
        refresh.execute(token)


@pytest.mark.unit
@pytest.mark.parametrize(
    "token",
    ["", "garbage", "eyJhbGciOiJIUzI1NiJ9.eyJ0eXBlIjoicmVmcmVzaCJ9.c2ln", "8c0f2b9e-0000-4000-8000-000000000000.secret"],
    ids=["empty", "garbage", "old-jwt", "unknown-session"],
)
def test_refresh_refuses_tokens_that_are_not_a_current_session(world, token) -> None:
    *_, refresh, _ = world

    with pytest.raises(InvalidRefreshTokenError):
        refresh.execute(token)


@pytest.mark.unit
def test_logout_closes_the_session_and_ignores_anything_else(world) -> None:
    user, _, sessions, _, _, tokens, refresh, logout = world
    token = tokens.open(user, remember=False, user_agent=None).refresh_token

    assert logout.execute(None) is False
    assert logout.execute("garbage") is False
    assert logout.execute(token) is True
    assert logout.execute(token) is False

    [session] = sessions.of(user.id)
    assert session.revoked_reason == RevokeReason.LOGOUT
    with pytest.raises(InvalidRefreshTokenError):
        refresh.execute(token)


@pytest.mark.unit
def test_policy_never_goes_past_the_absolute_cap() -> None:
    policy = SessionPolicy(browser_hours=48, remember_days=30, absolute_days=1)
    now = FakeClock().now

    assert policy.first_expiry(now, remember=True) == now + timedelta(days=1)
    assert policy.first_expiry(now, remember=False) == now + timedelta(days=1)


@pytest.mark.unit
def test_the_token_just_replaced_works_once_more_inside_the_grace_window(world) -> None:
    # Two tabs refresh at once with the same token: the second gets a new token, not a logout.
    user, _, sessions, clock, _, tokens, refresh, _ = world
    shared = tokens.open(user, remember=False, user_agent=None).refresh_token
    first_tab = refresh.execute(shared).refresh_token
    clock.advance(seconds=30)

    second_tab = refresh.execute(shared).refresh_token

    assert second_tab not in (shared, first_tab)
    [session] = sessions.of(user.id)
    assert session.revoked_at is None
    assert refresh.execute(second_tab).session.revoked_at is None


@pytest.mark.unit
def test_a_token_two_refreshes_old_revokes_even_inside_the_window(world) -> None:
    user, _, sessions, _, _, tokens, refresh, _ = world
    oldest = tokens.open(user, remember=False, user_agent=None).refresh_token
    middle = refresh.execute(oldest).refresh_token
    refresh.execute(middle)

    with pytest.raises(InvalidRefreshTokenError):
        refresh.execute(oldest)

    [session] = sessions.of(user.id)
    assert session.revoked_reason == RevokeReason.REUSED


@pytest.mark.unit
def test_without_grace_the_replaced_token_revokes_at_once(user_factory) -> None:
    user = user_factory()
    sessions, clock = FakeSessionRepository(), FakeClock()
    policy = SessionPolicy(reuse_grace_seconds=0)
    token = SessionTokens(sessions, lambda: policy, clock).open(user, remember=False, user_agent=None).refresh_token
    refresh = RefreshSession(sessions, FakeUserRepository([user]), lambda: policy, clock, FakeUnitOfWork())
    refresh.execute(token)
    clock.advance(seconds=1)

    with pytest.raises(InvalidRefreshTokenError):
        refresh.execute(token)
