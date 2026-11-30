"""Mount the Mateu backoffice inside the API (step 1.2, B-090)."""

import json
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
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

# Brand images (B-138), served by the API itself so the login page can show them before signing in.
BRAND_DIR = Path(__file__).parent / "static"
BRAND_PATH = f"{BACKOFFICE_PATH}/brand"
BRAND_FILES = frozenset({"logo-256.png", "logo-192.png", "favicon-32.png", "favicon-64.png"})
LOGO_URL = f"{BRAND_PATH}/logo-192.png"
FAVICON_URL = f"{BRAND_PATH}/favicon-64.png"
# The brand colour as Lumo variables on the shell: near black in light mode, near white in dark mode,
# so links and the selected menu entry stay readable after the theme toggle (light-dark()).
_DARK, _LIGHT = "#18181B", "#FAFAFA"
BRAND_STYLE = "; ".join(
    f"{name}: light-dark({light}, {dark})"
    for name, light, dark in (
        ("--lumo-primary-color", _DARK, _LIGHT),
        ("--lumo-primary-text-color", _DARK, _LIGHT),
        ("--lumo-primary-contrast-color", _LIGHT, _DARK),
        ("--lumo-primary-color-50pct", "rgba(24, 24, 27, 0.5)", "rgba(250, 250, 250, 0.5)"),
        ("--lumo-primary-color-10pct", "rgba(24, 24, 27, 0.1)", "rgba(250, 250, 250, 0.1)"),
    )
)


def add_brand(
    payload: object, logo: str = LOGO_URL, favicon: str = FAVICON_URL, style: str = BRAND_STYLE
) -> bool:
    """Fill the logo, favicon and brand colour of the app shell in a Mateu answer.

    Why it exists:
        The renderer draws ``logo``, ``favicon`` and ``style`` from the shell's
        metadata, but Mateu's Python ``@app`` cannot set them, and the
        renderer ignores ``accentColor`` (finding 2026-11-29-mateu-app-logo).
        Values a future Mateu sets itself are kept. Remove this once ``@app``
        takes them. Returns whether anything changed.
    """
    changed = False
    if isinstance(payload, dict):
        if payload.get("type") == "App" and "menu" in payload:
            for key, value in (("logo", logo), ("favicon", favicon), ("style", style)):
                if not payload.get(key):
                    payload[key] = value
                    changed = True
        for value in payload.values():
            changed = add_brand(value, logo, favicon, style) or changed
    elif isinstance(payload, list):
        for value in payload:
            changed = add_brand(value, logo, favicon, style) or changed
    return changed


# Texts Mateu's Python server writes in English whatever the locale (B-119), and their Spanish.
MATEU_TEXTS = {
    "New": "Nuevo",
    "Edit": "Editar",
    "Save": "Guardar",
    "Cancel": "Cancelar",
    "Delete": "Borrar",
    "Back to list": "Volver a la lista",
    "Select": "Elegir",
    "Prev": "Anterior",
    "Next": "Siguiente",
    "Add another": "Añadir otro",
    "Save and add another": "Guardar y añadir otro",
    "Saved": "Guardado",
    "Saved successfully": "Guardado",
    "Deleted": "Borrado",
}


def translate_mateu_texts(payload: object, texts: dict[str, str] = MATEU_TEXTS) -> bool:
    """Put in Spanish the button labels, drawer titles and notices Mateu writes in English.

    Why it exists:
        Mateu's Python server writes «New», «Save», «Back to list», «Saved»…
        in English, ignoring ``locale`` and the translator (B-119). Only those
        places are touched (a ``Button``'s label, a ``Drawer``'s title and the
        answer's ``messages``), and only an exact known text, so a clip titled
        «Delete» stays as it is. Remove this once Mateu translates them.
        Returns whether anything changed.
    """
    changed = False
    if isinstance(payload, dict):
        kind = payload.get("type")
        key = "label" if kind == "Button" else "headerTitle" if kind == "Drawer" else None
        if key and payload.get(key) in texts:
            payload[key] = texts[payload[key]]
            changed = True
        for name, value in payload.items():
            if name == "messages" and isinstance(value, list):
                for message in value:
                    if isinstance(message, dict) and message.get("text") in texts:
                        message["text"] = texts[message["text"]]
                        changed = True
            changed = translate_mateu_texts(value, texts) or changed
    elif isinstance(payload, list):
        for value in payload:
            changed = translate_mateu_texts(value, texts) or changed
    return changed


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
            if isinstance(payload, dict) and (
                prefix_navigations(payload)
                | keep_bulk_actions_local(payload)
                | add_brand(payload)
                | translate_mateu_texts(payload)
            ):
                body = json.dumps(payload).encode()
            headers = {k: v for k, v in response.headers.items() if k.lower() != "content-length"}
            return Response(body, status_code=response.status_code, headers=headers, media_type="application/json")
        return response

    @app.get(f"{BRAND_PATH}/{{name}}", include_in_schema=False)
    def brand_image(name: str) -> FileResponse:
        if name not in BRAND_FILES:
            raise HTTPException(status_code=404, detail="Not found")
        return FileResponse(
            BRAND_DIR / name, media_type="image/png", headers={"Cache-Control": "public, max-age=86400"}
        )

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
