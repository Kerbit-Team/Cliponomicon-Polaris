from uuid import uuid4

import pytest

from app.modules.accounts.domain.user import UserRole
from app.modules.accounts.wiring import (
    get_current_actor_from_user,
    get_current_user,
    get_optional_current_actor_from_user,
)
from app.shared.domain.actor import Actor, Role
from app.shared.wiring import get_current_actor, get_optional_current_actor


@pytest.mark.unit
def test_shared_identity_port_fails_when_not_bound() -> None:
    with pytest.raises(RuntimeError):
        get_current_actor(token="token")
    with pytest.raises(RuntimeError):
        get_optional_current_actor(token=None)


@pytest.mark.unit
def test_accounts_builds_actor_from_user(user_factory) -> None:
    user = user_factory(role=UserRole.ADMIN)

    expected = Actor(id=user.id, role=Role.ADMIN, name=user.username)
    assert get_current_actor_from_user(user) == expected
    assert get_optional_current_actor_from_user(user) == expected
    assert get_optional_current_actor_from_user(None) is None


@pytest.mark.unit
def test_user_role_is_the_shared_role() -> None:
    assert UserRole is Role


@pytest.mark.http
def test_bootstrap_binds_identity_port_to_accounts(app) -> None:
    assert app.dependency_overrides[get_current_actor] is get_current_actor_from_user
    assert (
        app.dependency_overrides[get_optional_current_actor]
        is get_optional_current_actor_from_user
    )


@pytest.mark.http
def test_actor_routes_keep_401_without_token(client) -> None:
    response = client.post(f"/videos/{uuid4()}/processing/retry")

    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.http
def test_actor_routes_keep_401_with_invalid_token(client) -> None:
    response = client.post(
        f"/videos/{uuid4()}/processing/retry",
        headers={"Authorization": "Bearer not-a-token"},
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "Could not validate credentials"}
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.http
def test_actor_routes_keep_403_for_lower_role(app, client, user_factory) -> None:
    admin = user_factory(role=UserRole.ADMIN)
    app.dependency_overrides[get_current_user] = lambda: admin

    response = client.post(f"/videos/{uuid4()}/processing/retry")

    assert response.status_code == 403
    assert response.json() == {"detail": "Not enough permissions"}
