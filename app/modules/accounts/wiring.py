from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from jose import JWTError
from sqlalchemy.orm import Session

from app.modules.accounts.application.login import LoginUser
from app.modules.accounts.application.oidc_login import OidcLogin, OidcProvider
from app.modules.accounts.application.password_hasher import PasswordHasher
from app.modules.accounts.application.register import RegisterUser
from app.modules.accounts.application.superuser import CreateSuperuser, ResetPassword
from app.modules.accounts.application.user_management import ChangePassword, DeleteUser, GetUser, ListUsers, UpdateUser
from app.modules.accounts.infrastructure.jwt_service import JwtService
from app.modules.accounts.infrastructure.oidc_provider import KeycloakOidcProvider
from app.modules.accounts.domain.ports import UserRepository
from app.modules.accounts.domain.user import User, UserRole, has_role_at_least
from app.modules.accounts.public import OidcSettings, SessionSettings
from app.modules.settings.public import read_settings
from app.modules.accounts.infrastructure.repository import SqlAlchemyUserRepository
from app.shared.infrastructure.messaging.context import remember_actor
from app.shared.domain.actor import Actor
from app.shared.infrastructure.db.session import SessionLocal, get_db
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from app.shared.infrastructure.logging import (
    set_auth_status,
    set_user_id,
    set_user_role,
    set_username,
)
from app.shared.domain.audit import AuditLog
from app.shared.infrastructure.audit import SqlAlchemyAuditLog
from app.shared.wiring import get_audit_log, get_unit_of_work, oauth2_scheme, optional_oauth2_scheme
from app.shared.domain.unit_of_work import UnitOfWork


def get_user_repository(db: Session = Depends(get_db)) -> UserRepository:
    return SqlAlchemyUserRepository(db)


def _set_authenticated_user_context(user: User) -> None:
    remember_actor(str(user.id))
    set_auth_status("authenticated")
    set_user_id(str(user.id))
    set_username(user.username)
    set_user_role(user.role.value)


def _remember_authenticated_user(request: Request, user: User) -> None:
    request.state.authenticated_user = user


def get_jwt_service() -> JwtService:
    session = read_settings(SessionSettings)
    return JwtService(
        access_token_minutes=session.access_token_minutes,
        refresh_token_days=session.refresh_token_days,
    )


def get_password_hasher() -> PasswordHasher:
    return PasswordHasher()


def get_register_user(
    user_repository: UserRepository = Depends(get_user_repository),
    password_hasher: PasswordHasher = Depends(get_password_hasher),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    audit_log: AuditLog = Depends(get_audit_log),
) -> RegisterUser:
    return RegisterUser(user_repository, password_hasher, unit_of_work, audit_log)


def get_list_users(user_repository: UserRepository = Depends(get_user_repository)) -> ListUsers:
    return ListUsers(user_repository)


def get_get_user(user_repository: UserRepository = Depends(get_user_repository)) -> GetUser:
    return GetUser(user_repository)


def get_update_user(
    user_repository: UserRepository = Depends(get_user_repository),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    audit_log: AuditLog = Depends(get_audit_log),
) -> UpdateUser:
    return UpdateUser(user_repository, unit_of_work, audit_log)


def get_delete_user(
    user_repository: UserRepository = Depends(get_user_repository),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    audit_log: AuditLog = Depends(get_audit_log),
) -> DeleteUser:
    return DeleteUser(user_repository, unit_of_work, audit_log)


def get_change_password(
    user_repository: UserRepository = Depends(get_user_repository),
    password_hasher: PasswordHasher = Depends(get_password_hasher),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    audit_log: AuditLog = Depends(get_audit_log),
) -> ChangePassword:
    return ChangePassword(user_repository, password_hasher, unit_of_work, audit_log)


def get_login_user(
    user_repository: UserRepository = Depends(get_user_repository),
    password_hasher: PasswordHasher = Depends(get_password_hasher),
    jwt_service: JwtService = Depends(get_jwt_service),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
) -> LoginUser:
    return LoginUser(user_repository, password_hasher, jwt_service, unit_of_work)


def get_oidc_provider() -> OidcProvider:
    return KeycloakOidcProvider(read_settings(OidcSettings))


def get_oidc_login(
    user_repository: UserRepository = Depends(get_user_repository),
    jwt_service: JwtService = Depends(get_jwt_service),
    oidc_provider: OidcProvider = Depends(get_oidc_provider),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
) -> OidcLogin:
    oidc = read_settings(OidcSettings)
    return OidcLogin(
        user_repository,
        jwt_service,
        oidc_provider,
        unit_of_work,
        default_role=UserRole(oidc.default_role.value),
        admin_group=oidc.admin_group,
    )


def get_current_user(
    request: Request,
    token: str = Depends(oauth2_scheme),
    jwt_service: JwtService = Depends(get_jwt_service),
    user_repository: UserRepository = Depends(get_user_repository),
) -> User:
    credentials_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    try:
        payload = jwt_service.decode_access_token(token)
        user_id = UUID(payload["sub"])
    except (JWTError, KeyError, ValueError):
        set_auth_status("invalid_token")
        raise credentials_error

    user = user_repository.get_by_id(user_id)

    if user is None:
        set_auth_status("unknown_user")
        raise credentials_error

    if not user.is_active:
        set_auth_status("inactive_user")
        raise credentials_error

    _set_authenticated_user_context(user)
    _remember_authenticated_user(request, user)

    return user


def get_optional_current_user(
    request: Request,
    token: str | None = Depends(optional_oauth2_scheme),
    jwt_service: JwtService = Depends(get_jwt_service),
    user_repository: UserRepository = Depends(get_user_repository),
) -> User | None:
    if token is None:
        return None

    try:
        payload = jwt_service.decode_access_token(token)
        user_id = UUID(payload["sub"])
    except (JWTError, KeyError, ValueError):
        set_auth_status("invalid_token")
        return None

    user = user_repository.get_by_id(user_id)

    if user is None:
        set_auth_status("unknown_user")
        return None

    if not user.is_active:
        set_auth_status("inactive_user")
        return None

    _set_authenticated_user_context(user)
    _remember_authenticated_user(request, user)

    return user


def require_role_at_least(required_role: UserRole):
    def dependency(current_user: User = Depends(get_current_user)) -> User:
        if not has_role_at_least(current_user.role, required_role):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not enough permissions",
            )

        return current_user

    return dependency


require_admin = require_role_at_least(UserRole.ADMIN)
require_super_admin = require_role_at_least(UserRole.SUPER_ADMIN)


def get_current_actor_from_user(current_user: User = Depends(get_current_user)) -> Actor:
    """Implementation of ``shared.wiring.get_current_actor`` based on the local JWT.

    Why it exists: ``accounts`` is the module that knows how to validate the
    token and load the user; ``app.bootstrap`` binds this function to the shared
    port, so other modules only see the ``Actor``.
    """
    return Actor(id=current_user.id, role=current_user.role, name=current_user.username)


def get_optional_current_actor_from_user(
    current_user: User | None = Depends(get_optional_current_user),
) -> Actor | None:
    """Implementation of ``shared.wiring.get_optional_current_actor``.

    Why it exists: same as ``get_current_actor_from_user`` for routes that also
    accept anonymous requests.
    """
    if current_user is None:
        return None

    return Actor(id=current_user.id, role=current_user.role, name=current_user.username)


@dataclass(frozen=True)
class AccountsServices:
    user_repository: UserRepository
    create_superuser: CreateSuperuser
    reset_password: ResetPassword
    jwt_service: JwtService
    register_user: RegisterUser
    list_users: ListUsers
    get_user: GetUser
    update_user: UpdateUser
    delete_user: DeleteUser
    change_password: ChangePassword


@contextmanager
def open_accounts_services(
    session_factory: Callable[[], Session] | None = None,
) -> Iterator[AccountsServices]:
    """Build the accounts use cases on a session of their own.

    Why it exists:
        The ``app`` command, the startup check and the backoffice identity run
        outside a FastAPI dependency, so they cannot use ``Depends``. This opens
        one session for the whole job and closes it at the end. Tests pass their
        own ``session_factory``.
    """
    factory = session_factory or SessionLocal
    with factory() as session:
        user_repository = SqlAlchemyUserRepository(session)
        password_hasher = PasswordHasher()
        unit_of_work = SqlAlchemyUnitOfWork(session)
        audit_log = SqlAlchemyAuditLog(session)
        yield AccountsServices(
            user_repository=user_repository,
            create_superuser=CreateSuperuser(user_repository, password_hasher, unit_of_work),
            reset_password=ResetPassword(user_repository, password_hasher, unit_of_work),
            jwt_service=get_jwt_service(),
            register_user=RegisterUser(user_repository, password_hasher, unit_of_work, audit_log),
            list_users=ListUsers(user_repository),
            get_user=GetUser(user_repository),
            update_user=UpdateUser(user_repository, unit_of_work, audit_log),
            delete_user=DeleteUser(user_repository, unit_of_work, audit_log),
            change_password=ChangePassword(user_repository, password_hasher, unit_of_work, audit_log),
        )


def resolve_user_from_access_token(
    token: str,
    session_factory: Callable[[], Session] | None = None,
) -> User | None:
    """Return the active user an access token belongs to, or None.

    Why it exists:
        The backoffice reads the token from its cookie in a middleware, outside
        ``Depends``, so it cannot use ``get_current_user``. It applies the same
        rules: a valid access token, an existing user and an active account.
    """
    with open_accounts_services(session_factory) as services:
        try:
            payload = services.jwt_service.decode_access_token(token)
            user_id = UUID(payload["sub"])
        except (JWTError, KeyError, ValueError):
            return None

        user = services.user_repository.get_by_id(user_id)

    if user is None or not user.is_active:
        return None
    return user
