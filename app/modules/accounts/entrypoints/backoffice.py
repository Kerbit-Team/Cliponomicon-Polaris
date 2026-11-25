"""Backoffice screens of accounts (Mateu views)."""

from typing import Annotated

from mateu_ui.uidl import Label, button, eyes_only, read_only, title, ui

from app.modules.accounts.application.overview import get_accounts_overview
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
