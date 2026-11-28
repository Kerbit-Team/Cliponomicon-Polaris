"""Managing accounts as an admin: list, read, edit, delete and set passwords (step 1.3c-1).

The rules used to live in the ``/users`` routes. They moved here so that the HTTP
API and the backoffice apply exactly the same ones. Error messages are the
``detail`` the API has always answered.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from app.modules.accounts.application.password_hasher import PasswordHasher
from app.modules.accounts.domain.ports import UserPersistenceConflictError, UserRepository
from app.modules.accounts.domain.user import AuthProvider, User, UserRole, can_create_user_with_role, can_manage_user
from app.modules.accounts.domain.sessions import RevokeReason, SessionRepository
from app.shared.domain.audit import AuditEntry, AuditLog
from app.shared.domain.unit_of_work import UnitOfWork

EDITABLE_FIELDS = ("username", "display_name", "bio", "role", "is_active")


class UserManagementError(Exception):
    """Base of the errors below; ``str(error)`` is the message shown to the client."""


class UserNotFoundError(UserManagementError):
    def __init__(self) -> None:
        super().__init__("User not found")


class UserPermissionError(UserManagementError):
    pass


class UsernameTakenError(UserManagementError):
    def __init__(self) -> None:
        super().__init__("Username already exists")


class PasswordNotChangeableError(UserManagementError):
    def __init__(self) -> None:
        super().__init__("Password cannot be changed for OIDC users")


class CurrentPasswordRequiredError(UserManagementError):
    def __init__(self) -> None:
        super().__init__("Current password is required")


class InvalidCurrentPasswordError(UserManagementError):
    def __init__(self) -> None:
        super().__init__("Invalid current password")


def load_target(user_repository: UserRepository, actor: User, user_id: UUID) -> tuple[User, bool]:
    """The user ``actor`` wants to act on, and whether it is the actor itself.

    Raises:
        UserNotFoundError: no such user.
        UserPermissionError: the target's rank is not below the actor's.
    """
    target = user_repository.get_by_id(user_id)
    if target is None:
        raise UserNotFoundError()
    if target.id == actor.id:
        return target, True
    if can_manage_user(actor.role, target.role):
        return target, False
    raise UserPermissionError("Not allowed to manage that user")


def _audit(audit_log: AuditLog, actor: User, action: str, target_id: UUID, metadata: dict[str, Any] | None = None) -> None:
    audit_log.record(
        AuditEntry(
            actor_id=actor.id,
            actor_name=actor.username,
            action=action,
            entity_type="user",
            entity_id=str(target_id),
            metadata=metadata or {},
        )
    )


def assignable_roles(actor_role: UserRole) -> list[UserRole]:
    """Roles ``actor_role`` may give to another account (never super_admin)."""
    return [role for role in UserRole if can_create_user_with_role(actor_role, role)]


class ListUsers:
    def __init__(self, user_repository: UserRepository) -> None:
        self.user_repository = user_repository

    def execute(self, actor: User) -> list[User]:
        """The actor and every account of a lower rank."""
        return [
            user
            for user in self.user_repository.list_users()
            if user.id == actor.id or can_manage_user(actor.role, user.role)
        ]


class GetUser:
    def __init__(self, user_repository: UserRepository) -> None:
        self.user_repository = user_repository

    def execute(self, actor: User, user_id: UUID) -> User:
        """Raises ``UserNotFoundError`` or ``UserPermissionError``."""
        return load_target(self.user_repository, actor, user_id)[0]


@dataclass(frozen=True)
class UpdateUserCommand:
    """Only the keys present in ``changes`` are touched.

    ``display_name`` or ``bio`` set to ``None`` clears them; ``username``,
    ``role`` or ``is_active`` set to ``None`` are ignored (as in the API).
    """

    user_id: UUID
    changes: dict[str, Any]


class UpdateUser:
    def __init__(
        self,
        user_repository: UserRepository,
        unit_of_work: UnitOfWork,
        audit_log: AuditLog,
        sessions: SessionRepository,
        now: Callable[[], datetime],
    ) -> None:
        self.user_repository = user_repository
        self.unit_of_work = unit_of_work
        self.audit_log = audit_log
        self.sessions = sessions
        self.now = now

    def execute(self, actor: User, command: UpdateUserCommand) -> User:
        """Edit a profile, role or active flag with the rank rules.

        Why it exists:
            Nobody changes their own role or active flag, super_admin is never
            assigned, and each role may only give the roles it may create.
            Every change is audited with its old and new values. Deactivating
            an account closes its sessions (B-136), so it cannot renew.

        Raises:
            UserNotFoundError, UserPermissionError, UsernameTakenError.
        """
        unknown = set(command.changes) - set(EDITABLE_FIELDS)
        if unknown:
            raise ValueError(f"Fields that cannot be edited: {sorted(unknown)}")
        target, is_self = load_target(self.user_repository, actor, command.user_id)
        changes = command.changes

        if is_self and ({"role", "is_active"} & set(changes)):
            raise UserPermissionError("Not allowed to change your own role or active status")
        role = changes.get("role")
        if role is not None:
            role = UserRole(role)
            if role == UserRole.SUPER_ADMIN:
                raise UserPermissionError("Not allowed to assign super admin role")
            if not can_create_user_with_role(actor.role, role):
                raise UserPermissionError("Not allowed to assign that role")
        username = changes.get("username")
        if username is not None:
            existing = self.user_repository.get_by_username(username)
            if existing is not None and existing.id != target.id:
                raise UsernameTakenError()

        # Read before saving: a repository may update the same object it returned.
        before = {key: _plain(getattr(target, key)) for key in changes}
        try:
            updated = self.user_repository.update(
                target.id,
                username=username,
                display_name=changes.get("display_name"),
                bio=changes.get("bio"),
                role=role.value if role is not None else None,
                is_active=changes.get("is_active"),
                clear_display_name="display_name" in changes and changes["display_name"] is None,
                clear_bio="bio" in changes and changes["bio"] is None,
            )
            if updated is None:
                raise UserNotFoundError()
            differences = {
                key: {"before": before[key], "after": _plain(getattr(updated, key))}
                for key in changes
                if before[key] != _plain(getattr(updated, key))
            }
            if differences:
                _audit(self.audit_log, actor, "user.update", target.id, {"changes": differences})
            if "is_active" in differences and not updated.is_active:
                self.sessions.revoke_all(target.id, RevokeReason.DEACTIVATED, self.now())
            self.unit_of_work.commit()
        except UserPersistenceConflictError:
            raise UsernameTakenError() from None
        return updated


class DeleteUser:
    def __init__(self, user_repository: UserRepository, unit_of_work: UnitOfWork, audit_log: AuditLog) -> None:
        self.user_repository = user_repository
        self.unit_of_work = unit_of_work
        self.audit_log = audit_log

    def execute(self, actor: User, user_id: UUID) -> None:
        """Raises ``UserNotFoundError`` or ``UserPermissionError`` (a super_admin is never deleted)."""
        target, _ = load_target(self.user_repository, actor, user_id)
        if target.role == UserRole.SUPER_ADMIN:
            raise UserPermissionError("Not allowed to delete a super admin")
        self.user_repository.delete(target.id)
        _audit(self.audit_log, actor, "user.delete", target.id, {"username": target.username, "role": target.role.value})
        self.unit_of_work.commit()


@dataclass(frozen=True)
class ChangePasswordCommand:
    user_id: UUID
    new_password: str
    current_password: str | None = None
    keep_session_id: UUID | None = None  # the session of whoever changes their own password stays open


class ChangePassword:
    def __init__(
        self,
        user_repository: UserRepository,
        password_hasher: PasswordHasher,
        unit_of_work: UnitOfWork,
        audit_log: AuditLog,
        sessions: SessionRepository,
        now: Callable[[], datetime],
    ) -> None:
        self.user_repository = user_repository
        self.password_hasher = password_hasher
        self.unit_of_work = unit_of_work
        self.audit_log = audit_log
        self.sessions = sessions
        self.now = now

    def execute(self, actor: User, command: ChangePasswordCommand) -> None:
        """Set a local account's password.

        Why it exists:
            Your own password needs the current one; an admin sets the password
            of a lower-rank account without it (audited, never the password
            itself). OIDC accounts keep theirs in the provider. Every session of
            the account is closed (B-136), but the one of whoever changes their
            own password (``keep_session_id``).

        Raises:
            UserNotFoundError, UserPermissionError, PasswordNotChangeableError,
            CurrentPasswordRequiredError, InvalidCurrentPasswordError.
        """
        target, is_self = load_target(self.user_repository, actor, command.user_id)
        if target.auth_provider != AuthProvider.LOCAL:
            raise PasswordNotChangeableError()
        if is_self:
            if command.current_password is None:
                raise CurrentPasswordRequiredError()
            if not self.password_hasher.verify_password(command.current_password, target.password_hash):
                raise InvalidCurrentPasswordError()
        self.user_repository.update(target.id, password_hash=self.password_hasher.hash_password(command.new_password))
        self.sessions.revoke_all(
            target.id, RevokeReason.PASSWORD_CHANGED, self.now(), keep=command.keep_session_id if is_self else None
        )
        if not is_self:
            _audit(self.audit_log, actor, "user.password.set", target.id, {"username": target.username})
        self.unit_of_work.commit()


def _plain(value: Any) -> Any:
    return value.value if isinstance(value, UserRole) else value
