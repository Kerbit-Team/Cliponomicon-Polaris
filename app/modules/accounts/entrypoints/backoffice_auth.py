"""Sign-in for the backoffice: login page, session cookie and the identity Mateu reads.

Mateu does not authenticate. When there is no session, its page sends the browser to
``/backoffice/login?continue=<url>``; this login uses ``LoginUser`` to open a
``backoffice`` session (step 1.9c) and keeps its token in an httpOnly cookie limited to
``/backoffice``. On every backoffice request, ``identity_for_request`` checks that session
and turns it into the ``Identity`` Mateu checks against ``@eyes_only``.
"""

from collections.abc import Callable
from html import escape
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Form, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from mateu_ui.uidl import Identity

from app.modules.accounts.application.login import (
    InactiveUserError,
    InvalidCredentialsError,
    LoginUser,
    LoginUserCommand,
)
from app.modules.accounts.application.sessions import Logout
from app.modules.accounts.domain.sessions import RefreshToken, SessionClient
from app.modules.accounts.domain.user import User, UserRole
from app.modules.accounts.wiring import get_backoffice_logout, get_login_user
from app.modules.accounts.public import SessionSettings
from app.modules.settings.public import read_settings
from config.settings import APP_NAME

BACKOFFICE_PATH = "/backoffice"
SESSION_COOKIE = "backoffice_session"
BACKOFFICE_ADMIN_ROLES = (UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)

router = APIRouter(prefix=BACKOFFICE_PATH, include_in_schema=False)


def identity_for_user(user: User, session_id: str | None = None) -> Identity:
    # "sub" lets screens record who made a change (e.g. the settings history); "sid" is the backoffice
    # session, so changing your own password keeps it open.
    claims = {"sub": str(user.id), "preferred_username": user.username}
    if session_id:
        claims["sid"] = session_id
    return Identity(roles=(user.role.value,), name=user.username, claims=claims)


def identity_for_request(
    request: Request,
    resolve_user: Callable[[str], User | None],
) -> User | None:
    """Read the session cookie, give Mateu the identity and return the user (or None).

    Why it exists:
        Mateu only reads ``request.state.mateu_identity``; without it every
        ``@eyes_only`` view answers 403. The user is also left in
        ``request.state.authenticated_user`` so the request log shows who it was.
        A missing, expired or invalid cookie simply means "no identity".
    """
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None

    user = resolve_user(token)
    if user is None:
        return None

    parsed = RefreshToken.parse(token)
    request.state.mateu_identity = identity_for_user(user, str(parsed.session_id) if parsed else None)
    request.state.authenticated_user = user
    return user


def safe_continue_path(value: str | None, request: Request) -> str:
    """Where to go after signing in: only a path of this backoffice, never another site.

    Why it exists:
        ``continue`` comes from the query string, so anyone could craft a login
        link that sends the user elsewhere after signing in (open redirect).
        Mateu passes an absolute URL of this same host; anything else falls back
        to the backoffice home.
    """
    home = f"{BACKOFFICE_PATH}/"
    if not value:
        return home

    parts = urlsplit(value)
    if parts.scheme not in ("", "http", "https"):
        return home
    if parts.netloc and parts.netloc != request.url.netloc:
        return home
    path = parts.path or "/"
    if path != BACKOFFICE_PATH and not path.startswith(f"{BACKOFFICE_PATH}/"):
        return home
    if path.startswith("//") or "\\" in path:
        return home
    return path + (f"?{parts.query}" if parts.query else "")


def _login_page(*, continue_path: str, username: str = "", error: str | None = None) -> str:
    error_html = f'<p class="error" role="alert">{escape(error)}</p>' if error else ""
    return f"""<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Entrar · {escape(APP_NAME)} backoffice</title>
<style>
  body {{ font-family: system-ui, sans-serif; background: #f4f5f7; margin: 0; }}
  main {{ max-width: 340px; margin: 12vh auto; background: #fff; padding: 2rem; border-radius: 8px;
          box-shadow: 0 1px 4px rgba(0,0,0,.12); }}
  h1 {{ font-size: 1.3rem; margin-top: 0; }}
  label {{ display: block; margin: 1rem 0 .3rem; font-size: .9rem; }}
  input {{ width: 100%; box-sizing: border-box; padding: .55rem; font-size: 1rem; }}
  button {{ margin-top: 1.4rem; width: 100%; padding: .6rem; font-size: 1rem; cursor: pointer; }}
  .error {{ color: #b00020; }}
  label.check {{ display: flex; gap: .5rem; align-items: center; }}
  label.check input {{ width: auto; }}
</style>
</head>
<body>
<main>
  <h1>{escape(APP_NAME)} backoffice</h1>
  {error_html}
  <form method="post" action="{BACKOFFICE_PATH}/login">
    <input type="hidden" name="continue" value="{escape(continue_path)}">
    <label for="username">Usuario</label>
    <input id="username" name="username" autocomplete="username" required value="{escape(username)}">
    <label for="password">Contraseña</label>
    <input id="password" name="password" type="password" autocomplete="current-password" required>
    <label class="check"><input type="checkbox" name="remember_me" value="on"> Recuérdame</label>
    <button type="submit">Entrar</button>
  </form>
</main>
</body>
</html>"""


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request) -> HTMLResponse:
    continue_path = safe_continue_path(request.query_params.get("continue"), request)
    return HTMLResponse(_login_page(continue_path=continue_path))


@router.post("/login")
def login(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    continue_: str | None = Form(default=None, alias="continue"),
    remember_me: str | None = Form(default=None),
    login_user: LoginUser = Depends(get_login_user),
) -> Response:
    continue_path = safe_continue_path(continue_, request)
    username = username.strip()
    remember = remember_me == "on"

    try:
        result = login_user.execute(
            LoginUserCommand(
                username=username,
                password=password,
                remember=remember,
                user_agent=request.headers.get("user-agent"),
                client=SessionClient.BACKOFFICE,
            )
        )
    except (InvalidCredentialsError, InactiveUserError):
        return HTMLResponse(
            _login_page(continue_path=continue_path, username=username, error="Usuario o contraseña incorrectos."),
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    if result.user.role.value not in BACKOFFICE_ADMIN_ROLES:
        return HTMLResponse(
            _login_page(continue_path=continue_path, username=username, error="Esta cuenta no tiene acceso al backoffice."),
            status_code=status.HTTP_403_FORBIDDEN,
        )

    response = RedirectResponse(continue_path, status_code=status.HTTP_303_SEE_OTHER)
    # The token of the session, checked on every request. Without «Recuérdame» it is a browser-session
    # cookie; with it, it lasts up to the cap and the server decides when the session ends.
    response.set_cookie(
        SESSION_COOKIE,
        result.refresh_token,
        max_age=read_settings(SessionSettings).absolute_days * 86400 if remember else None,
        path=BACKOFFICE_PATH,
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
    )
    return response


@router.get("/logout")
def logout(request: Request, close: Logout = Depends(get_backoffice_logout)) -> Response:
    close.execute(request.cookies.get(SESSION_COOKIE))
    response = RedirectResponse(f"{BACKOFFICE_PATH}/login", status_code=status.HTTP_303_SEE_OTHER)
    response.delete_cookie(SESSION_COOKIE, path=BACKOFFICE_PATH, httponly=True, samesite="strict")
    return response
