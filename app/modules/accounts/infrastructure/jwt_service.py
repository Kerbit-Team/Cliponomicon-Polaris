from datetime import datetime, timedelta, timezone
from typing import Any

from jose import jwt

from app.modules.accounts.domain.user import User
from config.settings import JWT_ALGORITHM, settings


class JwtService:
    def __init__(self, *, access_token_minutes: int = 15, refresh_token_days: int = 7) -> None:
        # Lifetimes come from SessionSettings (backoffice), read by the wiring on each request.
        self.access_token_minutes = access_token_minutes
        self.refresh_token_days = refresh_token_days

    def create_access_token(self, user: User) -> str:
        expires_at = datetime.now(timezone.utc) + timedelta(
            minutes=self.access_token_minutes,
        )
        payload = {
            "sub": str(user.id),
            "username": user.username,
            "role": user.role.value,
            "type": "access",
            "exp": expires_at,
        }

        return jwt.encode(
            payload,
            settings.secret_key,
            algorithm=JWT_ALGORITHM,
        )

    def create_refresh_token(self, user: User) -> str:
        expires_at = datetime.now(timezone.utc) + timedelta(
            days=self.refresh_token_days,
        )
        payload = {
            "sub": str(user.id),
            "type": "refresh",
            "exp": expires_at,
        }

        return jwt.encode(
            payload,
            settings.secret_key,
            algorithm=JWT_ALGORITHM,
        )

    def decode_access_token(self, token: str) -> dict[str, Any]:
        payload = jwt.decode(
            token,
            settings.secret_key,
            algorithms=[JWT_ALGORITHM],
        )
        if payload.get("type") != "access":
            raise ValueError("Invalid token type")
        return payload

    def decode_refresh_token(self, token: str) -> dict[str, Any]:
        payload = jwt.decode(
            token,
            settings.secret_key,
            algorithms=[JWT_ALGORITHM],
        )
        if payload.get("type") != "refresh":
            raise ValueError("Invalid token type")
        return payload
