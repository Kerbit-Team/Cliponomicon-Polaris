"""Mount the Mateu backoffice inside the API (step 1.2, B-090)."""

import json

from fastapi import FastAPI
from starlette.responses import Response
from mateu_ui.fastapi import add_mateu
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request

from app.bootstrap.backoffice.shell import build_shell
from app.modules.access.entrypoints import backoffice as access_backoffice
from app.modules.accounts.entrypoints import backoffice as accounts_backoffice
from app.modules.interactions.entrypoints import backoffice as interactions_backoffice
from app.modules.accounts.entrypoints.backoffice_auth import (
    BACKOFFICE_PATH,
    identity_for_request,
)
from app.modules.accounts.entrypoints.backoffice_auth import router as backoffice_auth_router
from app.modules.accounts.wiring import resolve_user_from_backoffice_session
from app.modules.settings.entrypoints.backoffice import build_section_views
from app.modules.media.entrypoints import backoffice as media_backoffice
from app.modules.orchestration.entrypoints import backoffice as orchestration_backoffice
from app.modules.videos.entrypoints import backoffice as videos_backoffice
from app.bootstrap.backoffice import status as status_backoffice
from app.shared.entrypoints import audit_backoffice
from app.modules.settings.wiring import section_registry

# Mateu answers some calls outside the prefix (uploads under /mateu/v3).
_IDENTITY_PREFIXES = (BACKOFFICE_PATH, "/mateu/")
_SYNC_PREFIX = f"{BACKOFFICE_PATH}/mateu/v3/sync"


def prefix_navigations(payload: dict, base: str = BACKOFFICE_PATH) -> bool:
    """Put the backoffice prefix in front of the ``NavigateTo`` paths Mateu answers.

    Why it exists:
        Mateu's own listing flows (open a row, save, create, cancel) answer
        ``NavigateTo /users/<id>`` without the mount point, and the renderer
        sends the browser there as is, so it lands on the API instead of the
        backoffice (B-118). Paths that already carry the prefix, relative
        ones and full URLs are left alone. Remove this once Mateu adds the
        base itself. Returns whether anything changed.
    """
    changed = False
    for command in payload.get("commands") or []:
        target = command.get("data") if command.get("type") == "NavigateTo" else None
        if isinstance(target, str) and target.startswith("/") and not target.startswith("//"):
            if target != base and not target.startswith(f"{base}/"):
                command["data"] = f"{base}{target}"
                changed = True
    return changed


def keep_bulk_actions_local(payload: object) -> bool:
    """Stop the listing toolbar actions (``action-on-row-*``) from bubbling.

    Why it exists:
        Mateu 3.0.6 marks the ``@list_toolbar_button`` actions of a capability
        listing with ``bubble: true``. The web client then hands them to a
        parent component, there is none, and the click is lost without a
        request (B-121). Mateu's test client does not show it. The listing
        answers them itself, so they must not bubble. Remove this once Mateu
        fixes it. Returns whether anything changed.
    """
    changed = False
    if isinstance(payload, dict):
        if payload.get("bubble") is True and str(payload.get("id", "")).startswith("action-on-row-"):
            payload["bubble"] = False
            changed = True
        for value in payload.values():
            changed = keep_bulk_actions_local(value) or changed
    elif isinstance(payload, list):
        for value in payload:
            changed = keep_bulk_actions_local(value) or changed
    return changed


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
    app.state.backoffice_user_resolver = resolve_user_from_backoffice_session

    @app.middleware("http")
    async def backoffice_identity(request: Request, call_next):
        if request.url.path.startswith(_IDENTITY_PREFIXES):
            resolver = request.app.state.backoffice_user_resolver
            # The lookup touches the database, which is synchronous.
            await run_in_threadpool(identity_for_request, request, resolver)
        response = await call_next(request)
        if request.url.path.startswith(_SYNC_PREFIX) and response.headers.get("content-type", "").startswith(
            "application/json"
        ):
            body = b"".join([chunk async for chunk in response.body_iterator])
            payload = json.loads(body) if body else None
            if isinstance(payload, dict) and (prefix_navigations(payload) | keep_bulk_actions_local(payload)):
                body = json.dumps(payload).encode()
            headers = {k: v for k, v in response.headers.items() if k.lower() != "content-length"}
            return Response(body, status_code=response.status_code, headers=headers, media_type="application/json")
        return response

    app.include_router(backoffice_auth_router)
    settings_views = {section.section_title: build_section_views(section) for section in section_registry.all()}
    add_mateu(
        app,
        build_shell([(label, form) for label, (form, _) in settings_views.items()]),
        accounts_backoffice,
        videos_backoffice,
        access_backoffice,
        interactions_backoffice,
        media_backoffice,
        orchestration_backoffice,
        audit_backoffice,
        status_backoffice,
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
        # Mateu's own texts (New, Save, Search…) in Spanish, whatever the browser language.
        locale="es",
        logout_url=f"{BACKOFFICE_PATH}/logout",
    )
