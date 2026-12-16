"""Mount the Mateu backoffice inside the API (step 1.2, B-090)."""

import json
from pathlib import Path

from fastapi import FastAPI, HTTPException, status
from fastapi.responses import FileResponse
from starlette.responses import Response
from mateu_ui.fastapi import add_mateu
from mateu_ui.uidl import favicon, logo
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request

from app.bootstrap.backoffice.shell import build_shell
from app.modules.access.entrypoints import backoffice as access_backoffice
from app.modules.accounts.entrypoints import backoffice as accounts_backoffice
from app.modules.backups.entrypoints import backoffice as backups_backoffice
from app.modules.interactions.entrypoints import backoffice as interactions_backoffice
from app.modules.accounts.entrypoints.backoffice_auth import (
    BACKOFFICE_PATH,
    identity_for_request,
)
from app.modules.accounts.entrypoints.backoffice_auth import router as backoffice_auth_router
from app.modules.accounts.wiring import resolve_user_from_backoffice_session
from app.modules.settings.entrypoints.backoffice import build_section_views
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


# The confirmation dialog of an action that asks first; the renderer would word it in English.
CONFIRMATION_TEXTS = {
    "title": "Confirmar",
    "message": "¿Seguro que quieres continuar?",
    "confirmationText": "Sí",
    "denialText": "No",
}
DELETE_CONFIRMATION_TEXTS = {
    "title": "¿Borrar los elementos seleccionados?",
    "message": "No se puede deshacer.",
    "confirmationText": "Borrar",
    "denialText": "Cancelar",
}
DELETE_ACTIONS = {"delete", "deleteSelected", "action-on-row-delete"}


def translate_mateu_texts(payload: object, texts: dict[str, str] = MATEU_TEXTS) -> bool:
    """Put in Spanish the button labels, drawer titles and notices Mateu writes in English.

    Why it exists:
        Mateu's Python server writes «New», «Save», «Back to list», «Saved»…
        in English, ignoring ``locale`` and the translator (B-119). Only those
        places are touched (a ``Button``'s label, a ``Drawer``'s title and the
        answer's ``messages``), and only an exact known text, so a clip titled
        «Delete» stays as it is. An action that asks for confirmation gets
        Spanish dialog texts when it brings none: ``@list_toolbar_button``
        cannot set them and Primer falls back to English. Remove this once
        Mateu translates them. Returns whether anything changed.
    """
    changed = False
    if isinstance(payload, dict):
        if payload.get("confirmationRequired") is True and not payload.get("confirmationTexts"):
            delete = payload.get("id") in DELETE_ACTIONS
            payload["confirmationTexts"] = dict(DELETE_CONFIRMATION_TEXTS if delete else CONFIRMATION_TEXTS)
            changed = True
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


def enable_row_selection(payload: object) -> bool:
    """Show the row checkboxes in every listing with a button that needs selected rows.

    Why it exists:
        Mateu only turns the checkboxes on when the listing is ``Deletable``.
        Any other one with ``@list_toolbar_button`` («Lanzar ahora», «Cancelar»,
        «Revocar»…) got a button that asks for selected rows and no way to
        select them. Mateu's test client does not show it: it selects through
        the API. Remove this once Mateu fixes it. Returns whether anything
        changed.
    """
    changed = False
    if isinstance(payload, dict):
        if payload.get("rowsSelectionEnabled") is False and any(
            isinstance(button, dict) and button.get("rowsSelectedRequired") is True
            for button in payload.get("toolbar") or []
        ):
            payload["rowsSelectionEnabled"] = True
            changed = True
        for value in payload.values():
            changed = enable_row_selection(value) or changed
    elif isinstance(payload, list):
        for value in payload:
            changed = enable_row_selection(value) or changed
    return changed


def mount_backoffice(app: FastAPI) -> None:
    """Serve the backoffice under /backoffice in the same app as the API.

    Why it exists:
        The backoffice is one more entrypoint of the backend, like the HTTP
        routes and the ``app`` command: its screens call the same use cases.
        The renderer page is served only when ``MATEU_UI`` points to the
        ``mateu-primer`` jar (the Docker image sets it); without it only the
        Mateu API answers, which is what the tests use. API routes always win
        over the page.
    """
    # Tests replace it to read users from their fakes.
    app.state.backoffice_user_resolver = resolve_user_from_backoffice_session

    @app.middleware("http")
    async def backoffice_identity(request: Request, call_next):
        user = None
        if request.url.path.startswith(_IDENTITY_PREFIXES):
            resolver = request.app.state.backoffice_user_resolver
            # The lookup touches the database, which is synchronous.
            user = await run_in_threadpool(identity_for_request, request, resolver)
        response = await call_next(request)
        if request.url.path.startswith(_SYNC_PREFIX) and response.headers.get("content-type", "").startswith(
            "application/json"
        ):
            body = b"".join([chunk async for chunk in response.body_iterator])
            payload = json.loads(body) if body else None
            if isinstance(payload, dict) and (
                keep_bulk_actions_local(payload) | enable_row_selection(payload) | translate_mateu_texts(payload)
            ):
                body = json.dumps(payload).encode()
            headers = {k: v for k, v in response.headers.items() if k.lower() != "content-length"}
            # Mateu refuses with 403 both a missing session and a missing role. Only a 401 makes its client go to the login.
            signed_out = user is None and response.status_code == status.HTTP_403_FORBIDDEN
            status_code = status.HTTP_401_UNAUTHORIZED if signed_out else response.status_code
            return Response(body, status_code=status_code, headers=headers, media_type="application/json")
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
    shell = build_shell([(label, form) for label, (form, _) in settings_views.items()])
    add_mateu(
        app,
        logo(LOGO_URL)(favicon(FAVICON_URL)(shell)),
        accounts_backoffice,
        videos_backoffice,
        access_backoffice,
        interactions_backoffice,
        orchestration_backoffice,
        backups_backoffice,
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
