import pytest
from datetime import datetime, timedelta, timezone

from jose import JWTError, jwt

from app.modules.accounts.infrastructure.jwt_service import JwtService
from app.modules.accounts.domain.user import UserRole
from config.settings import JWT_ALGORITHM, settings


@pytest.mark.unit
def test_jwt_service_creates_decodable_access_token(
    monkeypatch,
    user_factory,
) -> None:
    monkeypatch.setattr(settings, "secret_key", "test-secret")
    user = user_factory(username="alice", role=UserRole.ADMIN)
    jwt_service = JwtService()

    token = jwt_service.create_access_token(user)
    payload = jwt_service.decode_access_token(token)

    assert payload["sub"] == str(user.id)
    assert payload["username"] == "alice"
    assert payload["role"] == "admin"
    assert payload["type"] == "access"
    assert "exp" in payload


@pytest.mark.unit
def test_jwt_service_raises_for_invalid_token(monkeypatch) -> None:
    monkeypatch.setattr(settings, "secret_key", "test-secret")
    jwt_service = JwtService()

    with pytest.raises(JWTError):
        jwt_service.decode_access_token("not-a-valid-token")


@pytest.mark.unit
def test_jwt_service_rejects_an_old_refresh_jwt_as_access_token(monkeypatch, user_factory) -> None:
    # Refresh tokens were JWTs of type "refresh" before step 1.9a; one still around must not open the API.
    monkeypatch.setattr(settings, "secret_key", "test-secret")
    old_refresh = jwt.encode(
        {"sub": str(user_factory().id), "type": "refresh", "exp": datetime.now(timezone.utc) + timedelta(days=1)},
        "test-secret",
        algorithm=JWT_ALGORITHM,
    )

    with pytest.raises(ValueError):
        JwtService().decode_access_token(old_refresh)
