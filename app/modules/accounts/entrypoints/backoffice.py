"""Backoffice screens of accounts (Mateu views)."""

from dataclasses import dataclass, field
from enum import Enum
from typing import Annotated
from uuid import UUID

from mateu_ui.core.request_context import current_request
from mateu_ui.uidl import (
    Creatable,
    Deletable,
    Editable,
    Filterable,
    Help,
    Hidden,
    HiddenInEditor,
    Label,
    Length,
    ListingData,
    Listing,
    Multiline,
    Navigable,
    Password,
    Required,
    Searchable,
    SearchRequest,
    UserFacingException,
    button,
    eyes_only,
    read_only,
    title,
    ui,
)

from app.modules.accounts.application.overview import get_accounts_overview
from app.modules.accounts.application.register import (
    RegisterUserCommand,
    RoleNotAllowedError,
    UsernameAlreadyExistsError,
)
from app.modules.accounts.application.user_management import (
    ChangePasswordCommand,
    CurrentPasswordRequiredError,
    InvalidCurrentPasswordError,
    PasswordNotChangeableError,
    UpdateUserCommand,
    UserManagementError,
    UsernameTakenError,
    UserNotFoundError,
)
from app.modules.accounts.domain.user import AuthProvider, User, UserRole
from app.modules.accounts.entrypoints.backoffice_auth import BACKOFFICE_ADMIN_ROLES
from config.settings import APP_VERSION


def _open_accounts_services():
    # Imported here so this module can be imported (and its views registered) without a database.
    from app.modules.accounts.wiring import open_accounts_services

    return open_accounts_services()


@ui("status")
@title("Estado de la instancia")
@read_only
@eyes_only(roles=list(BACKOFFICE_ADMIN_ROLES))
class InstanceStatus:
    version: Annotated[str, Label("Versión")] = ""
    has_super_admin: Annotated[bool, Label("Hay super admin")] = False
    total_users: Annotated[int, Label("Usuarios")] = 0
    active_users: Annotated[int, Label("Usuarios activos")] = 0

    def __init__(self) -> None:
        # Mateu builds a new view on every request, so the data is always fresh.
        self._load()

    def _load(self) -> None:
        with _open_accounts_services() as services:
            overview = get_accounts_overview(services.user_repository)
        self.version = APP_VERSION
        self.has_super_admin = overview.has_super_admin
        self.total_users = overview.total_users
        self.active_users = overview.active_users

    @button("Refrescar")
    def refresh(self):
        self._load()
        return self


# ── Usuarios (step 1.3c-1) ────────────────────────────────────────────────────

USERS_ROUTE = "users"

ROLE_LABELS = {UserRole.SUPER_ADMIN: "Super admin", UserRole.ADMIN: "Admin", UserRole.USER: "Usuario"}


class RoleChoice(Enum):
    """``UserRole`` as the screens show it (Mateu uses ``__str__`` as the option text)."""

    USER = "user"
    ADMIN = "admin"
    SUPER_ADMIN = "super_admin"

    def __str__(self) -> str:
        return ROLE_LABELS[UserRole(self.value)]

_MESSAGES = {
    "Not allowed to manage that user": "No puedes gestionar ese usuario: su rango no es inferior al tuyo.",
    "Not allowed to change your own role or active status": "No puedes cambiar tu propio rol ni desactivar tu cuenta.",
    "Not allowed to assign super admin role": "El rol super admin no se puede asignar.",
    "Not allowed to assign that role": "No puedes asignar ese rol.",
    "Not allowed to delete a super admin": "Un super admin no se puede borrar.",
}


class AssignableRole(Enum):
    """Roles that can be given to a new account (super_admin never)."""

    USER = "user"
    ADMIN = "admin"

    def __str__(self) -> str:
        return ROLE_LABELS[UserRole(self.value)]


class Origin(Enum):
    LOCAL = "Local"
    OIDC = "OIDC"

    def __str__(self) -> str:
        return self.value


@dataclass
class UserRow:
    id: str = ""
    username: Annotated[str, Label("Usuario")] = ""
    display_name: Annotated[str, Label("Nombre")] = ""
    role: Annotated[str, Label("Rol")] = ""
    origin: Annotated[str, Label("Origen")] = ""
    is_active: Annotated[bool, Label("Activo")] = True
    last_login: Annotated[str, Label("Último acceso")] = ""


@dataclass
class UserFilters:
    role: Annotated[set[RoleChoice], Label("Rol")] = field(default_factory=set)
    origin: Annotated[set[Origin], Label("Origen")] = field(default_factory=set)
    is_active: Annotated[bool | None, Label("Activo")] = None


@title("Usuario")
@dataclass
class UserDetail:
    username: Annotated[str, Label("Usuario")] = ""
    display_name: Annotated[str, Label("Nombre")] = ""
    bio: Annotated[str, Label("Bio")] = ""
    role: Annotated[str, Label("Rol")] = ""
    origin: Annotated[str, Label("Origen")] = ""
    oidc_email: Annotated[str, Label("Correo (OIDC)")] = ""
    is_active: Annotated[bool, Label("Activo")] = True
    last_login: Annotated[str, Label("Último acceso")] = ""
    created_at: Annotated[str, Label("Creado")] = ""


@title("Editar usuario")
@dataclass
class UserEditor:
    id: Annotated[str, Hidden(), HiddenInEditor()] = ""
    username: Annotated[str, Label("Usuario"), Required(), Length(min=3, max=100)] = ""
    display_name: Annotated[str, Label("Nombre"), Length(max=120)] = ""
    bio: Annotated[str, Label("Bio"), Multiline(), Length(max=500)] = ""
    role: Annotated[RoleChoice, Label("Rol")] = RoleChoice.USER
    is_active: Annotated[bool, Label("Activo")] = True
    new_password: Annotated[
        str, Label("Nueva contraseña"), Password(), Help("Vacío = no se cambia. Solo cuentas locales.")
    ] = ""
    current_password: Annotated[
        str, Label("Tu contraseña actual"), Password(), Help("Solo si cambias tu propia contraseña.")
    ] = ""


@title("Nuevo usuario")
@dataclass
class NewUserForm:
    username: Annotated[str, Label("Usuario"), Required(), Length(min=3, max=100)] = ""
    password: Annotated[str, Label("Contraseña"), Password(), Required(), Length(min=8, max=128)] = ""
    role: Annotated[AssignableRole, Label("Rol")] = AssignableRole.USER


def _when(value) -> str:
    return value.strftime("%Y-%m-%d %H:%M") if value else ""


def _origin(user: User) -> Origin:
    return Origin.OIDC if user.auth_provider == AuthProvider.OIDC else Origin.LOCAL


def _row(user: User) -> UserRow:
    return UserRow(
        id=str(user.id),
        username=user.username,
        display_name=user.display_name or "",
        role=ROLE_LABELS[user.role],
        origin=_origin(user).value,
        is_active=user.is_active,
        last_login=_when(user.last_login_at),
    )


def _actor(services) -> User:
    """The signed-in admin, read again from the database on every call.

    Why it exists:
        The cookie only says who it was when it was issued; reading the user
        again means a role change or a deactivation applies at once.
    """
    request = current_request()
    principal = request.principal if request is not None else None
    raw_id = dict(principal.claims or {}).get("sub") if principal is not None else None
    actor = services.user_repository.get_by_id(UUID(raw_id)) if raw_id else None
    if actor is None or not actor.is_active:
        raise UserFacingException("Tu sesión ya no es válida. Vuelve a entrar.")
    return actor


def _user_facing(error: Exception) -> UserFacingException:
    if isinstance(error, UserNotFoundError):
        text = "Ese usuario ya no existe."
    elif isinstance(error, (UsernameTakenError, UsernameAlreadyExistsError)):
        text = "Ya existe un usuario con ese nombre."
    elif isinstance(error, RoleNotAllowedError):
        text = "No puedes crear un usuario con ese rol."
    elif isinstance(error, PasswordNotChangeableError):
        text = "Las cuentas OIDC no tienen contraseña aquí: se cambia en el proveedor."
    elif isinstance(error, CurrentPasswordRequiredError):
        text = "Para cambiar tu propia contraseña escribe también la actual."
    elif isinstance(error, InvalidCurrentPasswordError):
        text = "La contraseña actual no es correcta."
    else:
        text = _MESSAGES.get(str(error), str(error))
    return UserFacingException(text)


def _matches(user: User, text: str, filters: UserFilters | None) -> bool:
    if text and text not in user.username.lower() and text not in (user.display_name or "").lower():
        return False
    if filters is None:
        return True
    if filters.role and RoleChoice(user.role.value) not in filters.role:
        return False
    if filters.origin and _origin(user) not in filters.origin:
        return False
    return filters.is_active is None or user.is_active == filters.is_active


@ui(USERS_ROUTE)
@title("Usuarios")
@eyes_only(roles=list(BACKOFFICE_ADMIN_ROLES))
class UsersListing(
    Listing[UserRow],
    Searchable,
    Filterable[UserFilters],
    Navigable[UserDetail, str],
    Editable[UserEditor, str],
    Creatable[NewUserForm, str],
    Deletable[str],
):
    """Accounts the signed-in admin may manage: an admin sees users, a super admin admins and users.

    Every action calls the accounts use cases, the same ones as ``/users``,
    so the rank rules and the audit are the same as in the API.
    """

    def search(self, request: SearchRequest, http=None) -> ListingData:
        text = (request.search_text or "").strip().lower()
        filters = self.filters(request)
        with _open_accounts_services() as services:
            users = services.list_users.execute(_actor(services))
        users.sort(key=lambda user: user.username.lower())
        return ListingData.of(_row(user) for user in users if _matches(user, text, filters))

    def view(self, id, http=None) -> UserDetail:
        user = self._get(id)
        return UserDetail(
            username=user.username,
            display_name=user.display_name or "",
            bio=user.bio or "",
            role=ROLE_LABELS[user.role],
            origin=_origin(user).value,
            oidc_email=user.oidc_email or "",
            is_active=user.is_active,
            last_login=_when(user.last_login_at),
            created_at=_when(user.created_at),
        )

    def edit(self, id, http=None) -> UserEditor:
        user = self._get(id)
        return UserEditor(
            id=str(user.id),
            username=user.username,
            display_name=user.display_name or "",
            bio=user.bio or "",
            role=RoleChoice(user.role.value),
            is_active=user.is_active,
        )

    def save(self, editor: UserEditor, http=None) -> str:
        """Send only what changed, so editing your own bio does not count as touching your role."""
        user_id = UUID(editor.id)
        wanted = {
            "username": editor.username.strip(),
            "display_name": editor.display_name.strip() or None,
            "bio": editor.bio.strip() or None,
            "role": UserRole(RoleChoice(editor.role).value),
            "is_active": bool(editor.is_active),
        }
        with _open_accounts_services() as services:
            actor = _actor(services)
            try:
                current = services.get_user.execute(actor, user_id)
                changes = {key: value for key, value in wanted.items() if getattr(current, key) != value}
                if editor.new_password:
                    if len(editor.new_password) < 8:
                        raise UserFacingException("La nueva contraseña debe tener al menos 8 caracteres.")
                    services.change_password.execute(
                        actor,
                        ChangePasswordCommand(
                            user_id=user_id,
                            new_password=editor.new_password,
                            current_password=editor.current_password or None,
                        ),
                    )
                if changes:
                    services.update_user.execute(actor, UpdateUserCommand(user_id=user_id, changes=changes))
            except UserManagementError as error:
                raise _user_facing(error) from None
        return editor.id

    def creation_form(self, http=None) -> NewUserForm:
        return NewUserForm()

    def create(self, form: NewUserForm, http=None) -> str:
        with _open_accounts_services() as services:
            actor = _actor(services)
            try:
                created = services.register_user.execute(
                    RegisterUserCommand(
                        username=form.username.strip(),
                        password=form.password,
                        role=UserRole(AssignableRole(form.role).value),
                    ),
                    actor=actor,
                )
            except (RoleNotAllowedError, UsernameAlreadyExistsError) as error:
                raise _user_facing(error) from None
        return str(created.id)

    def delete_all_by_id(self, selected_ids: list, http=None) -> None:
        with _open_accounts_services() as services:
            actor = _actor(services)
            for raw_id in selected_ids:
                try:
                    services.delete_user.execute(actor, UUID(str(raw_id)))
                except UserManagementError as error:
                    raise _user_facing(error) from None

    def _get(self, id) -> User:
        with _open_accounts_services() as services:
            try:
                return services.get_user.execute(_actor(services), UUID(str(id)))
            except (UserManagementError, ValueError) as error:
                raise _user_facing(error if isinstance(error, UserManagementError) else UserNotFoundError()) from None
