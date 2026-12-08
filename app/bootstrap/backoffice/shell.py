"""The backoffice app shell: title and menu. Each screen lives in its module's entrypoints/backoffice.py."""

from mateu_ui.uidl import AppVariant, app, menu_item

from app.bootstrap.backoffice.status import InstanceStatus
from app.modules.access.entrypoints.backoffice import AccessRulesListing, TemporaryLinksListing
from app.modules.accounts.entrypoints.backoffice import MergeAccounts, SessionsListing, UsersListing
from app.modules.backups.entrypoints.backoffice import CopiesListing, DestinationsListing
from app.modules.interactions.entrypoints.backoffice import CommentsListing
from app.modules.media.entrypoints.backoffice import WorkerEventsListing
from app.modules.orchestration.entrypoints.backoffice import DeadFlowsListing, FlowsListing, ScheduledTasksListing
from app.modules.videos.entrypoints.backoffice import VideosListing
from app.shared.entrypoints.audit_backoffice import AuditListing
from config.settings import APP_NAME

_SHELLS: dict[tuple, type] = {}

# Brand of the backoffice (B-138): near black, like the black and white logo.
ACCENT_COLOR = "#18181B"
CONTENT, PEOPLE, OPERATIONS, SETTINGS = "Contenido", "Usuarios", "Operación", "Configuración"


def build_shell(settings_views: list[tuple[str, type]]) -> type:
    """The menu: fixed screens first, then one entry per settings section under «Configuración».

    Why it exists:
        Settings screens are generated from the registered sections, so the menu
        is built at startup too. Shells are cached because Mateu keeps a
        process-wide registry and tests build the app many times.
    """
    cache_key = tuple(view for _, view in settings_views)
    if cache_key in _SHELLS:
        return _SHELLS[cache_key]

    def status(self) -> InstanceStatus: ...

    def users(self) -> UsersListing: ...

    def sessions(self) -> SessionsListing: ...

    def merge_accounts(self) -> MergeAccounts: ...

    def videos(self) -> VideosListing: ...

    def access_rules(self) -> AccessRulesListing: ...

    def temporary_links(self) -> TemporaryLinksListing: ...

    def comments(self) -> CommentsListing: ...

    def worker_events(self) -> WorkerEventsListing: ...

    def flows(self) -> FlowsListing: ...

    def dead_flows(self) -> DeadFlowsListing: ...

    def scheduled_tasks(self) -> ScheduledTasksListing: ...

    def audit(self) -> AuditListing: ...

    def backup_destinations(self) -> DestinationsListing: ...

    def backup_copies(self) -> CopiesListing: ...

    namespace = {
        "__module__": __name__,
        # Grouped by topic (B-138); the menu keeps this order. A new screen joins its group here.
        "status": menu_item("Estado")(status),
        "videos": menu_item("Vídeos", group=CONTENT)(videos),
        "comments": menu_item("Comentarios", group=CONTENT)(comments),
        "access_rules": menu_item("Reglas de acceso", group=CONTENT)(access_rules),
        "temporary_links": menu_item("Enlaces temporales", group=CONTENT)(temporary_links),
        "users": menu_item("Usuarios", group=PEOPLE)(users),
        "sessions": menu_item("Sesiones", group=PEOPLE)(sessions),
        "merge_accounts": menu_item("Fusionar cuentas", group=PEOPLE)(merge_accounts),
        "flows": menu_item("Flujos", group=OPERATIONS)(flows),
        "dead_flows": menu_item("Flujos muertos", group=OPERATIONS)(dead_flows),
        "scheduled_tasks": menu_item("Tareas programadas", group=OPERATIONS)(scheduled_tasks),
        "worker_events": menu_item("Eventos del worker", group=OPERATIONS)(worker_events),
        "backup_copies": menu_item("Copias de seguridad", group=OPERATIONS)(backup_copies),
        "backup_destinations": menu_item("Destinos de copias", group=OPERATIONS)(backup_destinations),
        "audit": menu_item("Auditoría", group=OPERATIONS)(audit),
    }
    for label, view in settings_views:
        def item(self): ...

        item.__annotations__ = {"return": view}
        item.__name__ = f"settings_{view.__name__.lower()}"
        namespace[item.__name__] = menu_item(label, group=SETTINGS)(item)

    # Header (logo, title, theme switch) plus the grouped menu on the left. With groups, Mateu's
    # automatic choice would move the menu to the top.
    shell = app(APP_NAME, variant=AppVariant.HAMBURGER_MENU, theme_toggle=True, accent_color=ACCENT_COLOR)(
        type("BackofficeShell", (), namespace)
    )
    _SHELLS[cache_key] = shell
    return shell
