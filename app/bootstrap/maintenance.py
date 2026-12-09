"""The API during maintenance (B-080, answer of 2026-12-08): every route answers 503, the backoffice too."""

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

OPEN_PATHS = frozenset({"/health", "/version"})  # Docker keeps seeing the API alive
RETRY_AFTER_SECONDS = 60
MESSAGE = "En mantenimiento"


class MaintenanceMiddleware:
    """Answers 503 to every request while maintenance is on, except ``OPEN_PATHS``.

    Why it exists:
        A restore replaces the database under the API; a request served
        meanwhile would read or write half-loaded data. The check is
        ``app.state.maintenance_on``, read on each request, so tests swap it
        after ``create_app``; the real one answers from memory and never
        waits for NATS.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and _path(scope) not in OPEN_PATHS and scope["app"].state.maintenance_on():
            response = JSONResponse(
                {"detail": MESSAGE}, status_code=503, headers={"Retry-After": str(RETRY_AFTER_SECONDS)}
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


def _path(scope: Scope) -> str:
    path, root = scope.get("path", ""), scope.get("root_path", "")
    if root and path.startswith(root):
        path = path[len(root):]
    return path or "/"
