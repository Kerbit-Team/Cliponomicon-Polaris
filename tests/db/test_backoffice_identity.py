from contextlib import contextmanager

import pytest
from jose import jwt

from app.modules.accounts.entrypoints import backoffice as accounts_backoffice
from app.modules.accounts.infrastructure.jwt_service import JwtService
from app.modules.accounts.infrastructure.models import UserModel
from app.modules.accounts.infrastructure.mappers import user_model_to_domain
from app.modules.accounts.wiring import open_accounts_services, resolve_user_from_access_token
from config.settings import JWT_ALGORITHM, settings


def token_for(model: UserModel) -> str:
    return JwtService().create_access_token(user_model_to_domain(model))


@pytest.mark.db
def test_resolves_an_active_user_from_a_real_access_token(session_factory, owner) -> None:
    user = resolve_user_from_access_token(token_for(owner), session_factory)

    assert user is not None
    assert user.username == "owner"


@pytest.mark.db
def test_inactive_user_gets_no_identity(session_factory, owner) -> None:
    token = token_for(owner)
    with session_factory() as setup:
        setup.get(UserModel, owner.id).is_active = False
        setup.commit()

    assert resolve_user_from_access_token(token, session_factory) is None


@pytest.mark.db
@pytest.mark.parametrize("kind", ["garbage", "refresh", "expired", "other-key"])
def test_bad_tokens_get_no_identity(session_factory, owner, kind) -> None:
    domain_user = user_model_to_domain(owner)
    claims = {"sub": str(owner.id), "type": "access"}
    tokens = {
        "garbage": "not-a-token",
        "refresh": JwtService().create_refresh_token(domain_user),
        "expired": jwt.encode(
            {**claims, "exp": 1}, settings.secret_key, algorithm=JWT_ALGORITHM
        ),
        "other-key": jwt.encode(
            {**claims, "exp": 4102444800}, "another-secret", algorithm=JWT_ALGORITHM
        ),
    }

    assert resolve_user_from_access_token(tokens[kind], session_factory) is None


@pytest.mark.db
def test_status_view_reads_the_database(session_factory, owner, monkeypatch) -> None:
    monkeypatch.setattr(
        accounts_backoffice,
        "_open_accounts_services",
        contextmanager(lambda: (yield from _services(session_factory))),
    )

    view = accounts_backoffice.InstanceStatus()

    assert view.total_users == 1
    assert view.active_users == 1
    assert view.has_super_admin is False


def _services(session_factory):
    with open_accounts_services(session_factory) as services:
        yield services
