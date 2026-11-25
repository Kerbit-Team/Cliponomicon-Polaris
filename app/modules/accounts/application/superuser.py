from dataclasses import dataclass

from app.modules.accounts.application.password_hasher import PasswordHasher
from app.modules.accounts.application.register import (
    PublicUser,
    UsernameAlreadyExistsError,
    user_to_public,
)
from app.modules.accounts.domain.ports import UserPersistenceConflictError, UserRepository
from app.modules.accounts.domain.user import AuthProvider, UserCreate, UserRole
from app.shared.domain.unit_of_work import UnitOfWork

__all__ = [
    "CreateSuperuser",
    "CreateSuperuserCommand",
    "NotLocalUserError",
    "ResetPassword",
    "ResetPasswordCommand",
    "SuperuserAlreadyExistsError",
    "UserNotFoundError",
    "UsernameAlreadyExistsError",
    "has_superuser",
]


class SuperuserAlreadyExistsError(Exception):
    pass


class UserNotFoundError(Exception):
    pass


class NotLocalUserError(Exception):
    pass


@dataclass(frozen=True)
class CreateSuperuserCommand:
    username: str
    password: str


@dataclass(frozen=True)
class ResetPasswordCommand:
    username: str
    new_password: str


def has_superuser(user_repository: UserRepository) -> bool:
    return user_repository.has_user_with_role(UserRole.SUPER_ADMIN)


class CreateSuperuser:
    """Create the first super_admin of an instance from the console.

    Why it exists:
        Decision 31 (B-065) removed the automatic seed from environment variables;
        the owner creates the first super_admin with ``app create-superuser``.
        It skips ``can_create_user_with_role`` on purpose: nobody may create a
        super_admin through the API, only whoever controls the machine.
        Only one super_admin is created this way.

    Raises:
        SuperuserAlreadyExistsError: there is already a super_admin.
        UsernameAlreadyExistsError: the username is taken.
    """

    def __init__(
        self,
        user_repository: UserRepository,
        password_hasher: PasswordHasher,
        unit_of_work: UnitOfWork,
    ) -> None:
        self.user_repository = user_repository
        self.password_hasher = password_hasher
        self.unit_of_work = unit_of_work

    def execute(self, command: CreateSuperuserCommand) -> PublicUser:
        if has_superuser(self.user_repository):
            raise SuperuserAlreadyExistsError

        if self.user_repository.get_by_username(command.username) is not None:
            raise UsernameAlreadyExistsError

        user = UserCreate(
            username=command.username,
            display_name=None,
            bio=None,
            avatar_image=None,
            password_hash=self.password_hasher.hash_password(command.password),
            ldap=False,
            role=UserRole.SUPER_ADMIN,
        )

        try:
            created_user = self.user_repository.create(user)
            self.unit_of_work.commit()
        except UserPersistenceConflictError:
            self.unit_of_work.rollback()
            raise UsernameAlreadyExistsError

        return user_to_public(created_user)


class ResetPassword:
    """Set a new password for a local account from the console.

    Why it exists:
        It is the way back in when the owner loses the super_admin password
        (decision 31). It needs access to the machine, so it gives no new power
        to whoever already controls the installation.
        Existing tokens are not revoked yet: they stay valid until they expire,
        because sessions arrive in step 1.9 (B-067), which adds the revocation.

    Raises:
        UserNotFoundError: no user has that username.
        NotLocalUserError: the account signs in through OIDC and has no password here.
    """

    def __init__(
        self,
        user_repository: UserRepository,
        password_hasher: PasswordHasher,
        unit_of_work: UnitOfWork,
    ) -> None:
        self.user_repository = user_repository
        self.password_hasher = password_hasher
        self.unit_of_work = unit_of_work

    def execute(self, command: ResetPasswordCommand) -> PublicUser:
        user = self.user_repository.get_by_username(command.username)
        if user is None:
            raise UserNotFoundError

        if user.auth_provider != AuthProvider.LOCAL:
            raise NotLocalUserError

        updated_user = self.user_repository.update(
            user.id,
            password_hash=self.password_hasher.hash_password(command.new_password),
        )
        self.unit_of_work.commit()

        return user_to_public(updated_user)
