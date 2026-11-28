from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol
from uuid import UUID

from app.modules.accounts.application.password_hasher import PasswordHasher
from app.modules.accounts.application.register import PublicUser, user_to_public
from app.modules.accounts.application.sessions import SessionTokens
from app.modules.accounts.domain.ports import UserRepository
from app.modules.accounts.domain.sessions import AuthSession, SessionClient
from app.modules.accounts.domain.user import AuthProvider, User
from app.shared.domain.unit_of_work import UnitOfWork


class InvalidCredentialsError(Exception):
    pass


class InactiveUserError(Exception):
    pass


class AccessTokenService(Protocol):
    def create_access_token(self, user: User, session_id: UUID | None = None) -> str:
        pass


@dataclass(frozen=True)
class LoginUserCommand:
    username: str
    password: str
    remember: bool = False
    user_agent: str | None = None
    client: SessionClient = SessionClient.API


@dataclass(frozen=True)
class LoginResult:
    access_token: str
    refresh_token: str
    token_type: str
    user: PublicUser
    session: AuthSession  # the entrypoint decides from it how long the refresh cookie lives


class LoginUser:
    def __init__(
        self,
        user_repository: UserRepository,
        password_hasher: PasswordHasher,
        access_token_service: AccessTokenService,
        session_tokens: SessionTokens,
        unit_of_work: UnitOfWork,
    ) -> None:
        self.user_repository = user_repository
        self.password_hasher = password_hasher
        self.access_token_service = access_token_service
        self.session_tokens = session_tokens
        self.unit_of_work = unit_of_work

    def execute(self, command: LoginUserCommand) -> LoginResult:
        user = self.user_repository.get_by_username(command.username)

        if user is None:
            raise InvalidCredentialsError

        if user.auth_provider != AuthProvider.LOCAL:
            raise InvalidCredentialsError

        if not self.password_hasher.verify_password(command.password, user.password_hash):
            raise InvalidCredentialsError

        if not user.is_active:
            raise InactiveUserError

        updated_user = self.user_repository.update(
            user.id,
            last_login_at=datetime.now(timezone.utc),
        )
        if updated_user is not None:
            user = updated_user
        opened = self.session_tokens.open(
            user, remember=command.remember, user_agent=command.user_agent, client=command.client
        )
        self.unit_of_work.commit()

        return LoginResult(
            access_token=self.access_token_service.create_access_token(user, opened.session.id),
            refresh_token=opened.refresh_token,
            token_type="bearer",
            user=user_to_public(user),
            session=opened.session,
        )
