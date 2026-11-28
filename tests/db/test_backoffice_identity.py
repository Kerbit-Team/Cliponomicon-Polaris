"""The backoffice cookie holds the token of a ``backoffice`` session, checked against the database (1.9c)."""

import pytest

from app.modules.accounts.application.sessions import SessionTokens
from app.modules.accounts.domain.sessions import RevokeReason, SessionClient, SessionPolicy
from app.modules.accounts.infrastructure.jwt_service import JwtService
from app.modules.accounts.infrastructure.mappers import user_model_to_domain
from app.modules.accounts.infrastructure.models import UserModel
from app.modules.accounts.infrastructure.sessions import SqlAlchemySessionRepository
from app.modules.accounts.wiring import resolve_user_from_backoffice_session
from app.shared.infrastructure.db.types import utc_now


def open_session(session_factory, owner, client=SessionClient.BACKOFFICE):
    with session_factory() as db:
        opened = SessionTokens(SqlAlchemySessionRepository(db), SessionPolicy, utc_now).open(
            user_model_to_domain(owner), remember=False, user_agent=None, client=client
        )
        db.commit()
    return opened


@pytest.mark.db
def test_resolves_the_user_of_an_open_backoffice_session(session_factory, owner) -> None:
    user = resolve_user_from_backoffice_session(open_session(session_factory, owner).refresh_token, session_factory)

    assert user is not None and user.username == "owner"


@pytest.mark.db
def test_a_closed_session_or_an_inactive_user_gets_no_identity(session_factory, owner) -> None:
    first, second = open_session(session_factory, owner), open_session(session_factory, owner)
    with session_factory() as db:
        SqlAlchemySessionRepository(db).save(first.session.revoked(RevokeReason.CLOSED_BY_ADMIN, utc_now()))
        db.get(UserModel, owner.id).is_active = False
        db.commit()

    assert resolve_user_from_backoffice_session(first.refresh_token, session_factory) is None
    assert resolve_user_from_backoffice_session(second.refresh_token, session_factory) is None


@pytest.mark.db
@pytest.mark.parametrize("kind", ["garbage", "api-session", "access-token"])
def test_other_tokens_get_no_identity(session_factory, owner, kind) -> None:
    tokens = {
        "garbage": "not-a-token",
        "api-session": open_session(session_factory, owner, SessionClient.API).refresh_token,
        # Before 1.9c the cookie held an access token
        "access-token": JwtService().create_access_token(user_model_to_domain(owner)),
    }

    assert resolve_user_from_backoffice_session(tokens[kind], session_factory) is None
