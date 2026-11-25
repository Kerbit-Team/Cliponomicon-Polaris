"""Backoffice screens of settings: one generated form per registered section (decision 32a).

Each section's Pydantic class is the metadata: field titles, descriptions, types and
limits become the form, so a module adds a setting by adding a field and nothing here
changes. Only ``super_admin`` sees and edits the configuration.
"""

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from types import NoneType, UnionType
from typing import Annotated, Any, Union, get_args, get_origin
from uuid import UUID

from mateu_ui.core.request_context import current_request
from mateu_ui.uidl import (
    Disabled,
    Help,
    Label,
    Message,
    MessageVariant,
    Multiline,
    Navigate,
    OnRowSelected,
    Password,
    eyes_only,
    read_only,
    title,
    toolbar,
    ui,
)

from app.modules.settings.application.errors import (
    ChangeNotFoundError,
    EncryptionKeyError,
    SectionValidationError,
    UnknownSectionError,
)
from app.modules.settings.domain.model import MASK, UNSET, ChangeAuthor, SettingChange
from app.modules.settings.domain.section import SettingsSection, is_secret_field
from app.shared.domain.actor import Role

SETTINGS_ROLES = [Role.SUPER_ADMIN.value]
SUPPORTED_TYPES = (int, float, bool, str)
STATUS_SUFFIX = "_status"


def _open_settings_services():
    # Imported here so the views can be built and registered without a database.
    from app.modules.settings.wiring import open_settings_services

    return open_settings_services()


def _store():
    from app.modules.settings.wiring import settings_store

    return settings_store


@dataclass
class SettingChangeRow:
    id: Annotated[str, Label("Id")] = ""
    field: Annotated[str, Label("Campo")] = ""
    before: Annotated[str, Label("Antes")] = ""
    after: Annotated[str, Label("Después")] = ""
    by: Annotated[str, Label("Quién")] = ""
    when: Annotated[str, Label("Cuándo")] = ""


def settings_route(section: type[SettingsSection]) -> str:
    return f"settings/{section.section_key}"


def _author() -> ChangeAuthor:
    request = current_request()
    principal = request.principal if request is not None else None
    claims = dict(principal.claims or {}) if principal is not None else {}
    raw_id = claims.get("sub")
    return ChangeAuthor(
        id=UUID(raw_id) if raw_id else None,
        name=(principal.name if principal is not None else None) or "desconocido",
    )


@dataclass(frozen=True)
class FieldAdapter:
    """How one section field is shown in the form and read back from it."""

    view_type: Any
    markers: tuple[Any, ...]
    to_view: Callable[[Any], Any]
    from_view: Callable[[Any], Any]


def _same(value: Any) -> Any:
    return value


def _lines_to_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return value
    return [line.strip() for line in str(value or "").splitlines() if line.strip()]


def _list_to_lines(value: Any) -> str:
    return "\n".join(value or [])


def _empty_to_none(value: Any) -> Any:
    return None if value == "" else value


def field_adapter(section: type[SettingsSection], name: str) -> FieldAdapter:
    """Choose the form widget of a section field from its type.

    Why it exists:
        The form is generated from the section (decision 32a), so each Python
        type needs a widget and a conversion both ways: ``list[str]`` is a text
        box with one value per line, an ``Enum`` a drop-down, ``X | None`` a
        field that may be left empty (``None``: "no value" or "no limit").

    Raises:
        TypeError: a type the form cannot show (the app fails at startup,
        so a new section is never half shown).
    """
    annotation = section.model_fields[name].annotation
    args = get_args(annotation)
    optional = get_origin(annotation) in (Union, UnionType) and NoneType in args
    base = next((arg for arg in args if arg is not NoneType), annotation) if optional else annotation

    if get_origin(base) is list and get_args(base) == (str,):
        return FieldAdapter(str, (Multiline(),), _list_to_lines, _lines_to_list)
    if isinstance(base, type) and issubclass(base, Enum):
        return FieldAdapter(base | None if optional else base, (), _same, _same)
    if base in SUPPORTED_TYPES:
        if not optional:
            return FieldAdapter(base, (), _same, _same)
        # An empty text box comes back as "" (or None): both mean "no value".
        return FieldAdapter(base | None, (), _same, _empty_to_none)
    raise TypeError(
        f"Settings field {section.__name__}.{name} has a type the backoffice cannot show yet: {annotation}"
    )


def _describe(section: type[SettingsSection], change: SettingChange, value: Any) -> str:
    if value is UNSET:
        default = section.model_fields[change.key].default if change.key in section.model_fields else None
        return "(por defecto)" if change.encrypted else f"(por defecto: {default})"
    if change.encrypted:
        return MASK
    if value is None:
        return "(vacío)"
    if isinstance(value, list):
        return ", ".join(value) or "(vacío)"
    return str(value)


def _change_rows(section: type[SettingsSection], changes: list[SettingChange]) -> list[SettingChangeRow]:
    rows = []
    for change in changes:
        field = section.model_fields.get(change.key)
        rows.append(
            SettingChangeRow(
                id=str(change.id),
                field=(field.title if field and field.title else change.key),
                before=_describe(section, change, change.old),
                after=_describe(section, change, change.new),
                by=change.changed_by_name or "",
                when=change.changed_at.strftime("%Y-%m-%d %H:%M:%S") if change.changed_at else "",
            )
        )
    return rows


def _reload(route: str) -> Navigate:
    # Navigate takes a path from the site root, so it needs the mount point (/backoffice).
    request = current_request()
    base = (request.base_url or "") if request is not None else ""
    return Navigate(f"{base.rstrip('/')}/{route}")


def _error_message(error: Exception) -> Message:
    if isinstance(error, SectionValidationError):
        text = "Revisa estos valores: " + "; ".join(f"{label}: {message}" for label, message in error.errors)
    elif isinstance(error, EncryptionKeyError):
        text = f"No se pueden guardar ni leer secretos: {error}"
    elif isinstance(error, ChangeNotFoundError):
        text = "Ese cambio ya no existe."
    else:
        text = "No se pudo guardar."
    return Message(text, variant=MessageVariant.ERROR)


_VIEWS: dict[type[SettingsSection], tuple[type, type]] = {}


def history_route(section: type[SettingsSection]) -> str:
    return f"{settings_route(section)}/history"


def build_section_views(section: type[SettingsSection]) -> tuple[type, type]:
    """Generate (once per process) the two Mateu views of one settings section: form and history.

    Why it exists:
        Decision 32a: the section's Pydantic class is the metadata of its form.
        Mateu needs a class per screen, so they are built here from the fields:
        title → label, description → help, ``SecretStr`` → password box that is
        always empty (secrets are write-only, decision 32b) plus a read-only
        "configured / not configured" field.
        The history is a separate, read-only screen (a grid inside an editable
        form would let people add and edit rows): pick a row and press
        "Restaurar" to put back the value before that change.
        Views are cached because Mateu keeps a process-wide registry.

    Raises:
        TypeError: a field type the form cannot show (see ``field_adapter``).
    """
    if section in _VIEWS:
        return _VIEWS[section]

    form_route = settings_route(section)
    log_route = history_route(section)
    secret_fields = [name for name in section.model_fields if is_secret_field(section, name)]
    adapters = {name: field_adapter(section, name) for name in section.model_fields if name not in secret_fields}

    # ---------------------------------------------------------------- form
    annotations: dict[str, Any] = {}
    defaults: dict[str, Any] = {}
    for name, field in section.model_fields.items():
        label = field.title or name
        if name in secret_fields:
            help_text = ((field.description or "") + " Déjalo vacío para no cambiarlo.").strip()
            annotations[name] = Annotated[str, Label(label), Password(), Help(help_text)]
            defaults[name] = ""
            annotations[name + STATUS_SUFFIX] = Annotated[str, Label(f"{label}: estado"), Disabled()]
            defaults[name + STATUS_SUFFIX] = ""
            continue
        adapter = adapters[name]
        markers: list[Any] = [Label(label), *adapter.markers]
        if field.description:
            markers.append(Help(field.description))
        annotations[name] = Annotated[adapter.view_type, *markers]
        defaults[name] = adapter.to_view(field.default)

    def form_init(self) -> None:
        store = _store()
        store.invalidate()  # the backoffice always shows what is stored now
        current = store.get(section)
        for name in section.model_fields:
            if name in secret_fields:
                setattr(self, name, "")
                setattr(self, name + STATUS_SUFFIX, "Configurado" if getattr(current, name) else "Sin configurar")
            else:
                setattr(self, name, adapters[name].to_view(getattr(current, name)))

    def save(self):
        changes = {
            name: getattr(self, name) if name in secret_fields else adapters[name].from_view(getattr(self, name))
            for name in section.model_fields
        }
        try:
            with _open_settings_services() as services:
                changed = services.update_settings.execute(section.section_key, changes, _author())
        except (SectionValidationError, EncryptionKeyError, UnknownSectionError) as error:
            return _error_message(error)
        text = "Cambios guardados." if changed else "No había cambios."
        return [Message(text, variant=MessageVariant.SUCCESS), _reload(form_route)]

    def open_history(self):
        return _reload(log_route)

    form = type(
        f"{section.__name__}View",
        (),
        {
            "__annotations__": annotations,
            "__module__": __name__,
            "__init__": form_init,
            "save": toolbar("Guardar", button_style="primary")(save),
            "open_history": toolbar("Historial")(open_history),
            **defaults,
        },
    )
    form = ui(form_route)(title(f"Configuración: {section.section_title}")(eyes_only(roles=SETTINGS_ROLES)(form)))

    # ------------------------------------------------------------- history
    def history_init(self) -> None:
        self.selected_change = ""
        with _open_settings_services() as services:
            self.history = _change_rows(section, services.repository.list_changes(section.section_key))

    def select_change(self, row: SettingChangeRow):
        self.selected_change = row.id
        return self

    def restore(self):
        if not self.selected_change:
            return Message("Elige antes un cambio del historial.", variant=MessageVariant.WARNING)
        try:
            change_id = UUID(self.selected_change)
            with _open_settings_services() as services:
                services.restore_setting.execute(change_id, _author())
        except ValueError:
            return _error_message(ChangeNotFoundError(self.selected_change))
        except (SectionValidationError, EncryptionKeyError, ChangeNotFoundError, UnknownSectionError) as error:
            return _error_message(error)
        return [Message("Valor restaurado.", variant=MessageVariant.SUCCESS), _reload(form_route)]

    def back(self):
        return _reload(form_route)

    history = type(
        f"{section.__name__}HistoryView",
        (),
        {
            "__annotations__": {
                "selected_change": Annotated[
                    str,
                    Label("Cambio seleccionado"),
                    Disabled(),
                    Help("Pulsa una fila y después «Restaurar» para volver al valor de antes de ese cambio."),
                ],
                "history": Annotated[list[SettingChangeRow], Label("Últimos cambios"), OnRowSelected("select_change")],
            },
            "__module__": __name__,
            "__init__": history_init,
            "select_change": select_change,
            "restore": toolbar("Restaurar")(restore),
            "back": toolbar("Volver")(back),
            "selected_change": "",
            "history": [],
        },
    )
    history = ui(log_route)(
        title(f"Historial: {section.section_title}")(read_only(eyes_only(roles=SETTINGS_ROLES)(history)))
    )

    _VIEWS[section] = (form, history)
    return form, history
