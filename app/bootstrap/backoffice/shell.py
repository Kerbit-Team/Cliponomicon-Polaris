"""The backoffice app shell: title and menu. Each screen lives in its module's entrypoints/backoffice.py."""

from mateu_ui.uidl import app, menu_item

from app.modules.accounts.entrypoints.backoffice import InstanceStatus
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

    namespace = {"__module__": __name__, "status": menu_item("Estado")(status)}
    for label, view in settings_views:
        def item(self): ...

        item.__annotations__ = {"return": view}
        item.__name__ = f"settings_{view.__name__.lower()}"
        namespace[item.__name__] = menu_item(label, group="Configuración")(item)

    shell = app(f"{APP_NAME} backoffice")(type("BackofficeShell", (), namespace))
    _SHELLS[cache_key] = shell
    return shell
