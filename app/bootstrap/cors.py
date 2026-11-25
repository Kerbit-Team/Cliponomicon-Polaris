"""CORS whose allowed origins come from the backoffice (CorsSettings), read on every request."""

from collections.abc import Callable

from starlette.concurrency import run_in_threadpool
from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send


class SettingsCORSMiddleware:
    """Starlette's CORS with origins that may change while the app runs.

    Why it exists:
        ``CORSMiddleware`` takes its origins once, when the app starts, but the
        owner edits them in the backoffice (decision 32c). This reads them on
        every HTTP request (from memory; the settings store reloads at most once
        a minute, so it runs in a thread) and keeps one ``CORSMiddleware`` per
        set of origins. No origins means no CORS headers at all, as before.
    """

    def __init__(self, app: ASGIApp, allowed_origins: Callable[[], list[str]]) -> None:
        self.app = app
        self.allowed_origins = allowed_origins
        self._cached: tuple[tuple[str, ...], CORSMiddleware] | None = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        origins = tuple(await run_in_threadpool(self.allowed_origins))
        if not origins:
            await self.app(scope, receive, send)
            return

        await self._middleware_for(origins)(scope, receive, send)

    def _middleware_for(self, origins: tuple[str, ...]) -> CORSMiddleware:
        if self._cached is None or self._cached[0] != origins:
            middleware = CORSMiddleware(
                self.app,
                allow_origins=list(origins),
                allow_credentials=True,
                allow_methods=["*"],
                allow_headers=["*"],
            )
            self._cached = (origins, middleware)
        return self._cached[1]
