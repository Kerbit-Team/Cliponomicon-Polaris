from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.modules.accounts.application.password_hasher import PasswordHasher
from app.modules.accounts.domain.ports import UserPersistenceConflictError, UserRepository
from app.modules.accounts.domain.user import AuthProvider, User, UserCreate, UserRole, can_create_user_with_role
from app.shared.domain.audit import AuditEntry, AuditLog
from app.shared.domain.unit_of_work import UnitOfWork


class UsernameAlreadyExistsError(Exception):
    pass


class RoleNotAllowedError(Exception):
    def __init__(self) -> None:
        super().__init__("Not allowed to create a user with that role")


@dataclass(frozen=True)
class RegisterUserCommand:
    username: str
    password: str
    role: UserRole = UserRole.USER


@dataclass(frozen=True)
class PublicUser:
    id: UUID
    username: str
    display_name: str | None
    bio: str | None
    ldap: bool
    role: UserRole
    is_active: bool
    last_seen_version: str | None
    last_login_at: datetime | None
    created_at: datetime
    updated_at: datetime
    auth_provider: AuthProvider = AuthProvider.LOCAL
    oidc_subject: str | None = None
    oidc_email: str | None = None
    oidc_name: str | None = None
    oidc_groups: list[str] | None = None


class RegisterUser:
    def __init__(
        self,
        user_repository: UserRepository,
        password_hasher: PasswordHasher,
        unit_of_work: UnitOfWork,
        audit_log: AuditLog | None = None,
    ) -> None:
        self.user_repository = user_repository
        self.password_hasher = password_hasher
        self.unit_of_work = unit_of_work
        self.audit_log = audit_log

    def execute(self, command: RegisterUserCommand, actor: User | None = None) -> PublicUser:
        """Create a local account.

        Why it exists:
            With ``actor`` (an admin creating an account) the role must be one
            the actor may give, and the creation is audited. Without it (setup
            and tests) no rank check applies.

        Raises:
            RoleNotAllowedError, UsernameAlreadyExistsError.
        """
        if actor is not None and not can_create_user_with_role(actor.role, command.role):
            raise RoleNotAllowedError()
        existing_user = self.user_repository.get_by_username(command.username)

        if existing_user is not None:
            raise UsernameAlreadyExistsError

        user = UserCreate(
            username=command.username,
            display_name=None,
            bio=None,
            avatar_image=None,
            password_hash=self.password_hasher.hash_password(command.password),
            ldap=False,
            role=command.role,
        )

        try:
            created_user = self.user_repository.create(user)
            if actor is not None and self.audit_log is not None:
                self.audit_log.record(
                    AuditEntry(
                        actor_id=actor.id,
                        actor_name=actor.username,
                        action="user.create",
                        entity_type="user",
                        entity_id=str(created_user.id),
                        metadata={"username": created_user.username, "role": created_user.role.value},
                    )
                )
            self.unit_of_work.commit()
        except UserPersistenceConflictError:
            raise UsernameAlreadyExistsError

        return user_to_public(created_user)


def user_to_public(user: User) -> PublicUser:
    return PublicUser(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        bio=user.bio,
        ldap=user.ldap,
        auth_provider=user.auth_provider,
        oidc_subject=user.oidc_subject,
        oidc_email=user.oidc_email,
        oidc_name=user.oidc_name,
        oidc_groups=user.oidc_groups,
        role=user.role,
        is_active=user.is_active,
        last_seen_version=user.last_seen_version,
        last_login_at=user.last_login_at,
        created_at=user.created_at,
        updated_at=user.updated_at,
    )
