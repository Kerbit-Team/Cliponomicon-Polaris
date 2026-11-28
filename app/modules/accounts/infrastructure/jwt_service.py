from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from jose import jwt

from app.modules.accounts.domain.user import User
from config.settings import JWT_ALGORITHM, settings


class JwtService:
    """Signs the access tokens. Refresh tokens are not JWTs any more: they belong to a session (B-067)."""

    def __init__(self, *, access_token_minutes: int = 15) -> None:
        # The lifetime comes from SessionSettings (backoffice), read by the wiring on each request.
        self.access_token_minutes = access_token_minutes

    def create_access_token(self, user: User, session_id: UUID | None = None) -> str:
        """``sid`` names the session the token came from (1.9c); the API does not check it on each request."""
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
        if session_id is not None:
            payload["sid"] = str(session_id)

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
