from abc import ABC, abstractmethod
from datetime import datetime
from uuid import UUID
from app.modules.accounts.domain.user import User, UserCreate, UserRole


class UserPersistenceConflictError(Exception):
    pass


class UserRepository(ABC):
    @abstractmethod
    def get_by_id(self, user_uuid: UUID, *, lock: bool = False) -> User | None:
        """``lock`` holds the row until the transaction ends (``SELECT … FOR UPDATE``)."""

    @abstractmethod
    def get_by_username(self, username: str) -> User | None:
        pass

    @abstractmethod
    def get_by_oidc_subject(self, subject: str) -> User | None:
        pass

    @abstractmethod
    def list_users(self) -> list[User]:
        pass

    @abstractmethod
    def has_user_with_role(self, role: UserRole) -> bool:
        pass

    @abstractmethod
    def count_with_role(self, role: UserRole) -> int:
        pass

    @abstractmethod
    def move_oidc_identity(self, from_uuid: UUID, to_uuid: UUID) -> User | None:
        """Give ``to_uuid`` the SSO identity of ``from_uuid`` and leave the latter without one (B-082).

        The receiver becomes an SSO account without a password; returns it, or None if either is missing.
        """

    @abstractmethod
    def create(self, user: UserCreate) -> User:
        pass

    @abstractmethod
    def update(
        self,
        user_uuid: UUID,
        *,
        username: str | None = None,
        display_name: str | None = None,
        bio: str | None = None,
        avatar_image: bytes | None = None,
        password_hash: str | None = None,
        oidc_email: str | None = None,
        oidc_name: str | None = None,
        oidc_groups: list[str] | None = None,
        role: str | None = None,
        is_active: bool | None = None,
        last_login_at: datetime | None = None,
        clear_display_name: bool = False,
        clear_bio: bool = False,
        clear_avatar_image: bool = False,
    ) -> User | None:
        pass

    @abstractmethod
    def delete(self, user_uuid: UUID) -> bool:
        pass
