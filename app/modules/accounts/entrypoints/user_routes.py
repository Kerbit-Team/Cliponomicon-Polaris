from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import Response

from app.modules.accounts.application.user_management import (
    ChangePassword,
    ChangePasswordCommand,
    CurrentPasswordRequiredError,
    DeleteUser,
    GetUser,
    InvalidCurrentPasswordError,
    ListUsers,
    PasswordNotChangeableError,
    UpdateUser,
    UpdateUserCommand,
    UserManagementError,
    UsernameTakenError,
    UserNotFoundError,
    UserPermissionError,
)
from app.modules.accounts.domain.ports import UserRepository
from app.modules.accounts.domain.user import User
from app.modules.accounts.application.session_management import CloseUserSessions, ListUserSessions
from app.modules.accounts.entrypoints.auth_schemas import SessionResponse
from app.modules.accounts.entrypoints.user_schemas import (
    PasswordChangeRequest,
    UserResponse,
    UserUpdateRequest,
)
from app.modules.accounts.wiring import (
    get_change_password,
    get_close_user_sessions,
    get_current_session_id,
    get_list_user_sessions,
    get_current_user,
    get_delete_user,
    get_get_user,
    get_list_users,
    get_update_user,
    get_user_repository,
    require_admin,
)
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.wiring import get_unit_of_work


router = APIRouter(prefix="/users", tags=["users"])

MAX_AVATAR_BYTES = 2 * 1024 * 1024


def _detect_image_media_type(image: bytes) -> str:
    if image.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if image.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if image.startswith(b"GIF87a") or image.startswith(b"GIF89a"):
        return "image/gif"
    if image.startswith(b"RIFF") and image[8:12] == b"WEBP":
        return "image/webp"

    return "application/octet-stream"


def _is_supported_image(image: bytes) -> bool:
    return _detect_image_media_type(image) in {
        "image/jpeg",
        "image/png",
        "image/gif",
        "image/webp",
    }


def _fields_set(request: UserUpdateRequest) -> set[str]:
    fields_set = getattr(request, "model_fields_set", None)
    if fields_set is not None:
        return fields_set

    return getattr(request, "__fields_set__", set())



_ERROR_STATUS = {
    UserNotFoundError: status.HTTP_404_NOT_FOUND,
    UserPermissionError: status.HTTP_403_FORBIDDEN,
    UsernameTakenError: status.HTTP_409_CONFLICT,
    PasswordNotChangeableError: status.HTTP_400_BAD_REQUEST,
    CurrentPasswordRequiredError: status.HTTP_400_BAD_REQUEST,
    InvalidCurrentPasswordError: status.HTTP_401_UNAUTHORIZED,
}


def _http_error(error: UserManagementError) -> HTTPException:
    return HTTPException(status_code=_ERROR_STATUS[type(error)], detail=str(error))


def _target(get_user: GetUser, current_user: User, user_id: UUID) -> User:
    try:
        return get_user.execute(current_user, user_id)
    except UserManagementError as error:
        raise _http_error(error) from None


@router.get("", response_model=list[UserResponse])
def list_users(
    current_user: User = Depends(require_admin),
    list_users: ListUsers = Depends(get_list_users),
) -> list[UserResponse]:
    return [UserResponse.from_domain(user) for user in list_users.execute(current_user)]


@router.get("/{user_id}", response_model=UserResponse)
def get_user(
    user_id: UUID,
    current_user: User = Depends(get_current_user),
    get_user: GetUser = Depends(get_get_user),
) -> UserResponse:
    return UserResponse.from_domain(_target(get_user, current_user, user_id))


@router.patch("/{user_id}", response_model=UserResponse)
def update_user(
    user_id: UUID,
    request: UserUpdateRequest,
    current_user: User = Depends(get_current_user),
    update_user: UpdateUser = Depends(get_update_user),
) -> UserResponse:
    fields_set = _fields_set(request)
    changes = {field: getattr(request, field) for field in fields_set}
    try:
        updated_user = update_user.execute(current_user, UpdateUserCommand(user_id=user_id, changes=changes))
    except UserManagementError as error:
        raise _http_error(error) from None

    return UserResponse.from_domain(updated_user)


@router.put("/{user_id}/avatar", response_model=UserResponse)
async def update_avatar(
    user_id: UUID,
    avatar: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    get_user: GetUser = Depends(get_get_user),
    user_repository: UserRepository = Depends(get_user_repository),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
) -> UserResponse:
    _target(get_user, current_user, user_id)

    if avatar.content_type is None or not avatar.content_type.startswith("image/"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Avatar must be an image",
        )

    avatar_image = await avatar.read(MAX_AVATAR_BYTES + 1)
    if not avatar_image:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Avatar image cannot be empty",
        )
    if len(avatar_image) > MAX_AVATAR_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Avatar image is too large",
        )
    if not _is_supported_image(avatar_image):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Avatar must be a supported image",
        )

    updated_user = user_repository.update(user_id, avatar_image=avatar_image)
    unit_of_work.commit()
    if updated_user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    return UserResponse.from_domain(updated_user)


@router.delete("/{user_id}/avatar", response_model=UserResponse)
def delete_avatar(
    user_id: UUID,
    current_user: User = Depends(get_current_user),
    get_user: GetUser = Depends(get_get_user),
    user_repository: UserRepository = Depends(get_user_repository),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
) -> UserResponse:
    _target(get_user, current_user, user_id)

    updated_user = user_repository.update(user_id, clear_avatar_image=True)
    unit_of_work.commit()
    if updated_user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    return UserResponse.from_domain(updated_user)


@router.get("/{user_id}/avatar")
def get_avatar(
    user_id: UUID,
    current_user: User = Depends(get_current_user),
    get_user: GetUser = Depends(get_get_user),
) -> Response:
    target_user = _target(get_user, current_user, user_id)

    if target_user.avatar_image is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Avatar not found",
        )

    return Response(
        content=target_user.avatar_image,
        media_type=_detect_image_media_type(target_user.avatar_image),
    )


@router.patch("/{user_id}/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    user_id: UUID,
    request: PasswordChangeRequest,
    current_user: User = Depends(get_current_user),
    current_session: UUID | None = Depends(get_current_session_id),
    change_password: ChangePassword = Depends(get_change_password),
) -> Response:
    """Closes the user's sessions (B-136); changing your own keeps the session of this request."""
    try:
        change_password.execute(
            current_user,
            ChangePasswordCommand(
                user_id=user_id,
                new_password=request.new_password,
                current_password=request.current_password,
                keep_session_id=current_session,
            ),
        )
    except UserManagementError as error:
        raise _http_error(error) from None

    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(
    user_id: UUID,
    current_user: User = Depends(get_current_user),
    delete_user: DeleteUser = Depends(get_delete_user),
) -> Response:
    try:
        delete_user.execute(current_user, user_id)
    except UserManagementError as error:
        raise _http_error(error) from None

    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{user_id}/sessions", response_model=list[SessionResponse])
def list_user_sessions(
    user_id: UUID,
    current_user: User = Depends(get_current_user),
    list_sessions: ListUserSessions = Depends(get_list_user_sessions),
) -> list[SessionResponse]:
    """The open sessions of a user you manage (or your own), most recently used first."""
    try:
        return [SessionResponse.from_domain(session) for session in list_sessions.execute(current_user, user_id)]
    except UserManagementError as error:
        raise _http_error(error) from None


@router.delete("/{user_id}/sessions", status_code=status.HTTP_204_NO_CONTENT)
def close_user_sessions(
    user_id: UUID,
    current_user: User = Depends(get_current_user),
    close: CloseUserSessions = Depends(get_close_user_sessions),
) -> Response:
    """Close every session of a user you manage (audited)."""
    try:
        close.execute(current_user, user_id)
    except UserManagementError as error:
        raise _http_error(error) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)
