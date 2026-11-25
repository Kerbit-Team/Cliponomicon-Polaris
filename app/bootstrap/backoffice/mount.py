"""Mount the Mateu backoffice inside the API (step 1.2, B-090)."""

from fastapi import FastAPI
from mateu_ui.fastapi import add_mateu
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request

from app.bootstrap.backoffice.shell import build_shell
from app.modules.accounts.entrypoints import backoffice as accounts_backoffice
from app.modules.accounts.entrypoints.backoffice_auth import (
    BACKOFFICE_PATH,
    identity_for_request,
)
from app.modules.accounts.entrypoints.backoffice_auth import router as backoffice_auth_router
from app.modules.accounts.wiring import resolve_user_from_access_token
from app.modules.settings.entrypoints.backoffice import build_section_views
from app.modules.settings.wiring import section_registry

# Mateu answers some calls outside the prefix (uploads under /mateu/v3).
_IDENTITY_PREFIXES = (BACKOFFICE_PATH, "/mateu/")


def mount_backoffice(app: FastAPI) -> None:
    """Serve the backoffice under /backoffice in the same app as the API.

    Why it exists:
        The backoffice is one more entrypoint of the backend, like the HTTP
        routes and the ``app`` command: its screens call the same use cases.
        The renderer page is served only when ``MATEU_UI`` points to the
        ``mateu-vaadin`` jar (the Docker image sets it); without it only the
        Mateu API answers, which is what the tests use. API routes always win
        over the page.
    """
    # Tests replace it to read users from their fakes.
    app.state.backoffice_user_resolver = resolve_user_from_access_token

    @app.middleware("http")
    async def backoffice_identity(request: Request, call_next):
        if request.url.path.startswith(_IDENTITY_PREFIXES):
            resolver = request.app.state.backoffice_user_resolver
            # The lookup touches the database, which is synchronous.
            await run_in_threadpool(identity_for_request, request, resolver)
        return await call_next(request)

    app.include_router(backoffice_auth_router)
    settings_views = {section.section_title: build_section_views(section) for section in section_registry.all()}
    add_mateu(
        app,
        build_shell([(label, form) for label, (form, _) in settings_views.items()]),
        accounts_backoffice,
        *(view for views in settings_views.values() for view in views),
        base_url=BACKOFFICE_PATH,
        sign_in=[
            {
                "id": "local",
                "type": "redirect",
                "label": "Usuario y contraseña",
                "icon": "key",
                "url": f"{BACKOFFICE_PATH}/login",
            }
        ],
        login_on_start=True,
        logout_url=f"{BACKOFFICE_PATH}/logout",
    )
