from datetime import timedelta

import pytest

from app.modules.accounts.application.sessions import (
    ExchangeCode,
    InvalidExchangeCodeError,
    InvalidRefreshTokenError,
    RefreshSession,
    SessionTokens,
)
from app.modules.accounts.domain.sessions import RevokeReason, SessionPolicy
from tests.fakes import FakeClock, FakeSessionRepository, FakeUnitOfWork, FakeUserRepository


@pytest.fixture
def world(user_factory):
    user = user_factory(username="alice")
    users, sessions, clock = FakeUserRepository([user]), FakeSessionRepository(), FakeClock()
    tokens = SessionTokens(sessions, SessionPolicy, clock)
    code = tokens.open(user, remember=False, user_agent=None, for_exchange=True).refresh_token
    exchange = ExchangeCode(sessions, users, clock, FakeUnitOfWork())
    refresh = RefreshSession(sessions, users, SessionPolicy, clock, FakeUnitOfWork())
    return user, users, sessions, clock, code, exchange, refresh


@pytest.mark.unit
def test_the_code_gives_a_refresh_token_once(world) -> None:
    user, _, sessions, clock, code, exchange, refresh = world
    clock.advance(seconds=59)

    result = exchange.execute(code)

    assert result.user == user and result.refresh_token != code
    assert not result.session.waiting_exchange
    assert refresh.execute(result.refresh_token).session.revoked_at is None


@pytest.mark.unit
def test_a_waiting_session_cannot_refresh_with_its_code(world) -> None:
    *_, code, _, refresh = world

    with pytest.raises(InvalidRefreshTokenError):
        refresh.execute(code)


@pytest.mark.unit
def test_the_code_expires_after_a_minute(world) -> None:
    _, _, _, clock, code, exchange, _ = world
    clock.advance(seconds=60)

    with pytest.raises(InvalidExchangeCodeError):
        exchange.execute(code)


@pytest.mark.unit
def test_a_code_that_comes_back_revokes_the_session(world) -> None:
    user, _, sessions, _, code, exchange, refresh = world
    refresh_token = exchange.execute(code).refresh_token

    with pytest.raises(InvalidExchangeCodeError):
        exchange.execute(code)

    [session] = sessions.of(user.id)
    assert session.revoked_reason == RevokeReason.CODE_REUSED
    with pytest.raises(InvalidRefreshTokenError):
        refresh.execute(refresh_token)


@pytest.mark.unit
def test_the_code_gets_no_grace_window_as_a_refresh_token(world) -> None:
    # Right after the exchange, the code must not work at /auth/refresh as a "token just replaced".
    user, _, sessions, _, code, exchange, refresh = world
    exchange.execute(code)

    with pytest.raises(InvalidRefreshTokenError):
        refresh.execute(code)

    [session] = sessions.of(user.id)
    assert session.revoked_reason == RevokeReason.REUSED


@pytest.mark.unit
def test_a_refresh_token_is_not_an_exchange_code(world) -> None:
    user, _, _, clock, _, exchange, _ = world
    tokens = SessionTokens(FakeSessionRepository(), SessionPolicy, clock)
    exchange.sessions = tokens.sessions
    normal = tokens.open(user, remember=False, user_agent=None).refresh_token

    with pytest.raises(InvalidExchangeCodeError):
        exchange.execute(normal)


@pytest.mark.unit
def test_an_inactive_user_cannot_exchange(world) -> None:
    user, users, _, _, code, exchange, _ = world
    users.update(user.id, is_active=False)

    with pytest.raises(InvalidExchangeCodeError):
        exchange.execute(code)


@pytest.mark.unit
@pytest.mark.parametrize("code", ["garbage", "8c0f2b9e-0000-4000-8000-000000000000.secret"])
def test_unknown_codes_are_refused(world, code) -> None:
    *_, exchange, _ = world

    with pytest.raises(InvalidExchangeCodeError):
        exchange.execute(code)


@pytest.mark.unit
def test_a_wrong_secret_for_a_waiting_session_is_refused_without_revoking(world) -> None:
    user, _, sessions, _, code, exchange, _ = world
    session_id = code.split(".")[0]

    with pytest.raises(InvalidExchangeCodeError):
        exchange.execute(f"{session_id}.not-the-secret")

    [session] = sessions.of(user.id)
    assert session.revoked_at is None and exchange.execute(code)
    assert session.exchange_until - session.created_at == timedelta(seconds=60)


@pytest.mark.unit
def test_a_code_that_comes_back_after_refreshes_still_revokes(world) -> None:
    user, _, sessions, _, code, exchange, refresh = world
    refresh.execute(refresh.execute(exchange.execute(code).refresh_token).refresh_token)

    with pytest.raises(InvalidExchangeCodeError):
        exchange.execute(code)

    [session] = sessions.of(user.id)
    assert session.revoked_reason == RevokeReason.CODE_REUSED
