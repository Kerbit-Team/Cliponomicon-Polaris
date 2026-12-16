from uuid import UUID

from datetime import datetime, timedelta, timezone
from uuid import uuid4
from urllib.parse import urlencode, urlparse

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse, RedirectResponse
from jose import JWTError, jwt
from pydantic import ValidationError

from app.modules.accounts.application.login import (
    AccessTokenService,
    InactiveUserError,
    InvalidCredentialsError,
    LoginResult,
    LoginUser,
    LoginUserCommand,
)
from app.modules.accounts.application.session_management import CloseOwnSessions, ListOwnSessions, SessionNotFoundError
from app.modules.accounts.application.sessions import (
    ExchangeCode,
    InvalidExchangeCodeError,
    InvalidRefreshTokenError,
    Logout,
    RefreshSession,
)
from app.modules.accounts.domain.sessions import AuthSession
from app.modules.accounts.application.oidc_login import (
    OidcAuthenticationError,
    OidcLogin,
    OidcLoginCommand,
)
from app.modules.accounts.application.register import (
    RegisterUser,
    RegisterUserCommand,
    RoleNotAllowedError,
    UsernameAlreadyExistsError,
    user_to_public,
)
from app.modules.accounts.entrypoints.auth_schemas import (
    LoginRequest,
    LoginResponse,
    OidcAuthorizeResponse,
    OidcCallbackRequest,
    OidcExchangeRequest,
    RefreshTokenRequest,
    RegisterRequest,
    SessionResponse,
    UserResponse,
)
from app.modules.accounts.wiring import (
    get_close_own_sessions,
    get_current_session_id,
    get_current_user,
    get_exchange_code,
    get_list_own_sessions,
    get_jwt_service,
    get_login_user,
    get_logout,
    get_oidc_login,
    get_refresh_session,
    get_register_user,
    require_admin,
)
from app.modules.accounts.domain.user import User
from app.shared.infrastructure.logging import get_logger
from app.modules.accounts.public import CorsSettings, OidcSettings, RefreshTokenDelivery, SessionSettings
from app.shared.infrastructure.db.types import utc_now
from app.modules.settings.public import read_settings
from config.settings import JWT_ALGORITHM, settings


router = APIRouter(prefix="/auth", tags=["auth"])
logger = get_logger(__name__)
OIDC_STATE_AUDIENCE = "oidc-login"
REFRESH_COOKIE = "refresh_token"
# /auth and not /auth/refresh (decision 30b): the logout needs the cookie too.
REFRESH_COOKIE_PATH = "/auth"
TRUE_VALUES = {"1", "true", "on", "yes"}


def _uses_cookie(session_settings: SessionSettings) -> bool:
    return session_settings.refresh_token_delivery == RefreshTokenDelivery.COOKIE


def _set_refresh_cookie(response: Response, request: Request, token: str, session: AuthSession) -> None:
    """Put the refresh token in its httpOnly cookie (decision 30b).

    Why it exists:
        Without «Recuérdame» the cookie has no date, so the browser drops it when
        it closes; with it, it lasts as long as the session. ``Secure`` follows
        the scheme the API sees: behind a TLS proxy, Uvicorn needs
        ``--proxy-headers`` to see https.
    """
    session_settings = read_settings(SessionSettings)
    max_age = max(int((session.expires_at - utc_now()).total_seconds()), 0) if session.remember else None
    response.set_cookie(
        REFRESH_COOKIE,
        token,
        max_age=max_age,
        path=REFRESH_COOKIE_PATH,
        domain=session_settings.cookie_domain,
        secure=request.url.scheme == "https",
        httponly=True,
        samesite="strict",
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        REFRESH_COOKIE,
        path=REFRESH_COOKIE_PATH,
        domain=read_settings(SessionSettings).cookie_domain,
        httponly=True,
        samesite="strict",
    )


def _deliver(request: Request, response: Response, result: LoginResult) -> LoginResponse:
    """The login response, with the refresh token in the cookie or in the body as the settings say."""
    body = LoginResponse.from_result(result)
    if _uses_cookie(read_settings(SessionSettings)):
        _set_refresh_cookie(response, request, result.refresh_token, result.session)
        body.refresh_token = None
    return body


def _presented_refresh_token(request: Request, body: RefreshTokenRequest | None) -> str | None:
    """The body wins over the cookie, so a client in «body» mode works whatever cookie it still has."""
    if body is not None and body.refresh_token:
        return body.refresh_token
    return request.cookies.get(REFRESH_COOKIE)


async def _login_request_from_http_request(request: Request) -> LoginRequest:
    content_type = request.headers.get("content-type", "").lower()

    try:
        if content_type.startswith(("application/x-www-form-urlencoded", "multipart/form-data")):
            form = await request.form()
            return LoginRequest(
                username=str(form.get("username", "")),
                password=str(form.get("password", "")),
                remember_me=str(form.get("remember_me", "")).strip().lower() in TRUE_VALUES,
            )

        return LoginRequest.model_validate(await request.json())
    except ValidationError as error:
        detail = [
            {"loc": item["loc"], "msg": item["msg"], "type": item["type"]}
            for item in error.errors()
        ]
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=detail)


def _ensure_oidc_enabled() -> None:
    if not read_settings(OidcSettings).enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="OIDC login is not enabled",
        )


def _safe_local_path(return_to: str | None) -> str:
    if not return_to:
        return "/dashboard"

    cleaned = return_to.strip()
    if not cleaned.startswith("/") or cleaned.startswith("//") or "://" in cleaned:
        return "/dashboard"

    return cleaned


def _normalized_domain(value: str) -> str:
    candidate = value.strip().lower().rstrip("/")
    parsed = urlparse(candidate if "://" in candidate else f"https://{candidate}")
    return parsed.netloc


def _allowed_frontend_domains() -> set[str]:
    return {
        normalized
        for domain in (
            read_settings(OidcSettings).allowed_frontend_domains or read_settings(CorsSettings).allowed_origins
        )
        if (normalized := _normalized_domain(domain))
    }


def _frontend_state(return_to: str | None) -> dict[str, str]:
    parsed = urlparse(return_to or "")
    allowed_domains = _allowed_frontend_domains()

    if parsed.scheme in {"http", "https"} and parsed.netloc:
        domain = parsed.netloc.lower()
        if domain not in allowed_domains:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="OIDC return domain is not allowed",
            )

        origin = f"{parsed.scheme}://{parsed.netloc}"
        return {"frontend_origin": origin, "return_to": return_to or origin}

    return {
        "frontend_origin": "",
        "return_to": _safe_local_path(return_to),
    }


def _create_oidc_state(return_to: str | None = None) -> str:
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=10)
    frontend_state = _frontend_state(return_to)
    return jwt.encode(
        {
            "aud": OIDC_STATE_AUDIENCE,
            "nonce": str(uuid4()),
            "exp": expires_at,
            **frontend_state,
        },
        settings.secret_key,
        algorithm=JWT_ALGORITHM,
    )


def _validate_oidc_state(state: str) -> dict:
    try:
        return jwt.decode(
            state,
            settings.secret_key,
            algorithms=[JWT_ALGORITHM],
            audience=OIDC_STATE_AUDIENCE,
        )
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid OIDC state",
        )


def _oidc_redirect_uri() -> str:
    configured_redirect_uri = read_settings(OidcSettings).redirect_uri
    if configured_redirect_uri and configured_redirect_uri.strip():
        return configured_redirect_uri.strip()

    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="OIDC redirect URI is not configured",
    )


def _oidc_frontend_callback_uri(frontend_origin: str | None = None) -> str:
    if frontend_origin and frontend_origin.strip():
        callback_path = read_settings(OidcSettings).frontend_callback_path
        if not callback_path.startswith("/"):
            callback_path = f"/{callback_path}"

        return f"{frontend_origin.rstrip('/')}{callback_path}"

    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="OIDC frontend callback domain is not configured",
    )


def _redirect_with_query(base_url: str, params: dict[str, str]) -> str:
    separator = "&" if "?" in base_url else "?"
    return f"{base_url}{separator}{urlencode(params)}"


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
def register(
    request: RegisterRequest,
    current_user: User = Depends(require_admin),
    register_user: RegisterUser = Depends(get_register_user),
) -> UserResponse:
    try:
        user = register_user.execute(
            RegisterUserCommand(
                username=request.username,
                password=request.password,
                role=request.role,
            ),
            actor=current_user,
        )
    except RoleNotAllowedError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error))
    except UsernameAlreadyExistsError:
        logger.warning(
            "Register failed reason=username_exists requested_username=%s created_by=%s",
            request.username,
            current_user.id,
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username already exists",
        )

    logger.info(
        "User registered user_id=%s username=%s role=%s created_by=%s",
        user.id,
        user.username,
        user.role.value,
        current_user.id,
    )
    return UserResponse.from_public_user(user)


@router.post("/login", response_model=LoginResponse)
async def login(
    request: Request,
    response: Response,
    login_user: LoginUser = Depends(get_login_user),
) -> LoginResponse:
    login_request = await _login_request_from_http_request(request)

    try:
        result = login_user.execute(
            LoginUserCommand(
                username=login_request.username,
                password=login_request.password,
                remember=login_request.remember_me,
                user_agent=request.headers.get("user-agent"),
            )
        )
    except InvalidCredentialsError:
        logger.warning(
            "Login failed reason=invalid_credentials username=%s",
            login_request.username,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except InactiveUserError:
        logger.warning(
            "Login failed reason=inactive_user username=%s",
            login_request.username,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Inactive user",
        )

    logger.info(
        "Login succeeded user_id=%s username=%s role=%s session_id=%s remember=%s",
        result.user.id,
        result.user.username,
        result.user.role.value,
        result.session.id,
        result.session.remember,
    )
    return _deliver(request, response, result)


@router.post("/refresh", response_model=LoginResponse)
def refresh(
    request: Request,
    response: Response,
    body: RefreshTokenRequest | None = Body(default=None),
    refresh_session: RefreshSession = Depends(get_refresh_session),
    access_tokens: AccessTokenService = Depends(get_jwt_service),
):
    """Swap the refresh token (cookie or body) for a new pair; the old one stops working (decision 25)."""
    token = _presented_refresh_token(request, body)
    try:
        if not token:
            raise InvalidRefreshTokenError
        result = refresh_session.execute(token)
    except InvalidRefreshTokenError:
        failed = JSONResponse(
            {"detail": "Could not refresh credentials"},
            status_code=status.HTTP_401_UNAUTHORIZED,
            headers={"WWW-Authenticate": "Bearer"},
        )
        _clear_refresh_cookie(failed)
        return failed

    return _deliver(
        request,
        response,
        LoginResult(
            access_token=access_tokens.create_access_token(result.user, result.session.id),
            refresh_token=result.refresh_token,
            token_type="bearer",
            user=user_to_public(result.user),
            session=result.session,
        ),
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    body: RefreshTokenRequest | None = Body(default=None),
    logout_session: Logout = Depends(get_logout),
) -> Response:
    """Close the session of the refresh token (cookie or body) and drop the cookie; always 204.

    The access token is not stored, so it keeps working until it expires (15 min by default).
    """
    logout_session.execute(_presented_refresh_token(request, body))
    done = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_refresh_cookie(done)
    return done


@router.get("/oidc/authorize", response_model=OidcAuthorizeResponse)
def oidc_authorize(
    return_to: str | None = Query(default=None, min_length=1, max_length=2048),
    oidc_login: OidcLogin = Depends(get_oidc_login),
) -> OidcAuthorizeResponse:
    _ensure_oidc_enabled()
    state = _create_oidc_state(return_to)
    redirect_uri = _oidc_redirect_uri()
    state_payload = _validate_oidc_state(state)

    try:
        authorization_url = oidc_login.authorization_url(
            state=state,
            redirect_uri=redirect_uri,
        )
    except OidcAuthenticationError as error:
        logger.warning("OIDC authorize failed reason=%s", str(error))
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="OIDC login is not available",
        )

    logger.info(
        "OIDC authorize created redirect_uri=%s frontend_origin=%s return_to=%s",
        redirect_uri,
        state_payload.get("frontend_origin"),
        state_payload.get("return_to"),
    )
    return OidcAuthorizeResponse(authorization_url=authorization_url, state=state)


@router.get("/oidc/callback", response_class=RedirectResponse)
def oidc_callback_redirect(
    request: Request,
    code: str = Query(..., min_length=1),
    state: str = Query(..., min_length=1),
    oidc_login: OidcLogin = Depends(get_oidc_login),
) -> RedirectResponse:
    _ensure_oidc_enabled()
    state_payload = _validate_oidc_state(state)
    redirect_uri = _oidc_redirect_uri()
    logger.info(
        "OIDC callback received redirect_uri=%s frontend_origin=%s return_to=%s",
        redirect_uri,
        state_payload.get("frontend_origin"),
        state_payload.get("return_to"),
    )

    try:
        exchange_code = oidc_login.start_exchange(
            OidcLoginCommand(
                code=code,
                redirect_uri=redirect_uri,
                user_agent=request.headers.get("user-agent"),
            )
        )
    except (InactiveUserError, OidcAuthenticationError) as error:
        # The browser is here, coming from the provider: it goes back to the frontend, never to a JSON page.
        inactive = isinstance(error, InactiveUserError)
        logger.warning("OIDC login failed reason=%s", "inactive_user" if inactive else str(error))
        return_to = str(state_payload.get("return_to") or "/dashboard")
        redirect_url = _redirect_with_query(
            _oidc_frontend_callback_uri(str(state_payload.get("frontend_origin") or "")),
            {
                "error": "inactive_user" if inactive else "oidc_login_failed",
                "return_to": return_to,
            },
        )
        return RedirectResponse(redirect_url, status_code=status.HTTP_303_SEE_OTHER)

    # Only a one-time code: tokens in a URL stay in the history and the proxy logs (decision 29, B-003).
    return_to = str(state_payload.get("return_to") or "/dashboard")
    return RedirectResponse(
        _redirect_with_query(
            _oidc_frontend_callback_uri(str(state_payload.get("frontend_origin") or "")),
            {"code": exchange_code, "return_to": return_to},
        ),
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/oidc/exchange", response_model=LoginResponse)
def oidc_exchange(
    body: OidcExchangeRequest,
    request: Request,
    response: Response,
    exchange: ExchangeCode = Depends(get_exchange_code),
    access_tokens: AccessTokenService = Depends(get_jwt_service),
) -> LoginResponse:
    """Swap the code of the OIDC redirect for the tokens, as ``/auth/login`` returns them."""
    _ensure_oidc_enabled()
    try:
        result = exchange.execute(body.code)
    except InvalidExchangeCodeError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired code",
            headers={"WWW-Authenticate": "Bearer"},
        )
    logger.info("OIDC code exchanged user_id=%s session_id=%s", result.user.id, result.session.id)
    return _deliver(
        request,
        response,
        LoginResult(
            access_token=access_tokens.create_access_token(result.user, result.session.id),
            refresh_token=result.refresh_token,
            token_type="bearer",
            user=user_to_public(result.user),
            session=result.session,
        ),
    )


@router.post("/oidc/callback", response_model=LoginResponse)
def oidc_callback(
    request: OidcCallbackRequest,
    http_request: Request,
    response: Response,
    oidc_login: OidcLogin = Depends(get_oidc_login),
) -> LoginResponse:
    _ensure_oidc_enabled()
    _validate_oidc_state(request.state)

    try:
        result = oidc_login.execute(
            OidcLoginCommand(
                code=request.code,
                redirect_uri=_oidc_redirect_uri(),
                user_agent=http_request.headers.get("user-agent"),
            )
        )
    except InactiveUserError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Inactive user",
        )
    except OidcAuthenticationError as error:
        logger.warning("OIDC login failed reason=%s", str(error))
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="OIDC login failed",
            headers={"WWW-Authenticate": "Bearer"},
        )

    logger.info(
        "OIDC login succeeded user_id=%s username=%s role=%s",
        result.user.id,
        result.user.username,
        result.user.role.value,
    )
    return _deliver(http_request, response, result)


@router.get("/me", response_model=UserResponse)
def me(current_user: User = Depends(get_current_user)) -> UserResponse:
    return UserResponse.from_domain(current_user)


@router.get("/sessions", response_model=list[SessionResponse])
def list_my_sessions(
    current_user: User = Depends(get_current_user),
    current_session: UUID | None = Depends(get_current_session_id),
    list_sessions: ListOwnSessions = Depends(get_list_own_sessions),
) -> list[SessionResponse]:
    """Your open sessions, most recently used first; ``current`` marks the one of this access token."""
    return [
        SessionResponse.from_domain(view.session, current=view.current)
        for view in list_sessions.execute(current_user.id, current_session)
    ]


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def close_my_session(
    session_id: UUID,
    current_user: User = Depends(get_current_user),
    close: CloseOwnSessions = Depends(get_close_own_sessions),
) -> Response:
    try:
        close.one(current_user.id, session_id)
    except SessionNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/sessions", status_code=status.HTTP_204_NO_CONTENT)
def close_my_sessions(
    keep_current: bool = Query(False),
    current_user: User = Depends(get_current_user),
    current_session: UUID | None = Depends(get_current_session_id),
    close: CloseOwnSessions = Depends(get_close_own_sessions),
) -> Response:
    """Close every session of yours; with ``keep_current``, all but this one (a token without ``sid`` keeps none)."""
    close.all(current_user.id, current_session if keep_current else None)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
