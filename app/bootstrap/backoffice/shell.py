"""The backoffice app shell: title and menu. Each screen lives in its module's entrypoints/backoffice.py."""

from mateu_ui.uidl import app, menu_item

from app.bootstrap.backoffice.status import InstanceStatus
from app.modules.access.entrypoints.backoffice import AccessRulesListing, TemporaryLinksListing
from app.modules.accounts.entrypoints.backoffice import SessionsListing, UsersListing
from app.modules.interactions.entrypoints.backoffice import CommentsListing
from app.modules.media.entrypoints.backoffice import WorkerEventsListing
from app.modules.orchestration.entrypoints.backoffice import DeadFlowsListing, FlowsListing, ScheduledTasksListing
from app.modules.videos.entrypoints.backoffice import VideosListing
from app.shared.entrypoints.audit_backoffice import AuditListing
from config.settings import APP_NAME

_SHELLS: dict[tuple, type] = {}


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

    def videos(self) -> VideosListing: ...

    def access_rules(self) -> AccessRulesListing: ...

    def temporary_links(self) -> TemporaryLinksListing: ...

    def comments(self) -> CommentsListing: ...

    def worker_events(self) -> WorkerEventsListing: ...

    def flows(self) -> FlowsListing: ...

    def dead_flows(self) -> DeadFlowsListing: ...

    def scheduled_tasks(self) -> ScheduledTasksListing: ...

    def audit(self) -> AuditListing: ...

    namespace = {
        "__module__": __name__,
        "status": menu_item("Estado")(status),
        "users": menu_item("Usuarios")(users),
        "sessions": menu_item("Sesiones")(sessions),
        "videos": menu_item("Vídeos")(videos),
        "access_rules": menu_item("Reglas de acceso")(access_rules),
        "temporary_links": menu_item("Enlaces temporales")(temporary_links),
        "comments": menu_item("Comentarios")(comments),
        "worker_events": menu_item("Eventos del worker")(worker_events),
        "flows": menu_item("Flujos")(flows),
        "dead_flows": menu_item("Flujos muertos")(dead_flows),
        "scheduled_tasks": menu_item("Tareas programadas")(scheduled_tasks),
        "audit": menu_item("Auditoría")(audit),
    }
    for label, view in settings_views:
        def item(self): ...

        item.__annotations__ = {"return": view}
        item.__name__ = f"settings_{view.__name__.lower()}"
        namespace[item.__name__] = menu_item(label, group="Configuración")(item)

    shell = app(f"{APP_NAME} backoffice")(type("BackofficeShell", (), namespace))
    _SHELLS[cache_key] = shell
    return shell
