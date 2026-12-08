"""Backoffice screens of backups (Mateu views, B-080): only a super admin."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo

from mateu_ui.uidl import (
    Creatable,
    Deletable,
    Editable,
    Help,
    Hidden,
    HiddenInEditor,
    Label,
    Length,
    Listing,
    ListingData,
    Required,
    SearchRequest,
    UserFacingException,
    eyes_only,
    title,
    ui,
)

from app.modules.backups.application.copies import CopyView
from app.modules.backups.domain.deletion import is_full, restore_command
from app.modules.backups.domain.model import (
    BackupCopy,
    BackupError,
    BackupKind,
    BackupPermissionError,
    BackupStatus,
    CopyNotFoundError,
    CopyRunningError,
    Destination,
    DestinationInUseError,
    DestinationNotFoundError,
    InvalidDestinationError,
    NotLastCopyError,
)
from app.shared.domain.actor import Role
from app.shared.entrypoints.backoffice import backoffice_actor

DESTINATIONS_ROUTE = "backup-destinations"
COPIES_ROUTE = "backup-copies"

_FOLDER_HELP = (
    "Ruta absoluta de una carpeta montada en el contenedor del worker (p. ej. /backups). "
    "Al guardarla, el worker comprueba que puede escribir en ella."
)


def _open_backup_services():
    # Imported here so this module can be imported (and its views registered) without a database.
    from app.modules.backups.wiring import open_backup_services

    return open_backup_services()


def _clock() -> str:
    from app.modules.orchestration.public import OrchestrationSettings
    from app.modules.settings.public import read_settings

    return read_settings(OrchestrationSettings).timezone


def _when(value: datetime | None, zone: str) -> str:
    """Stored dates are naive UTC; the screens show them on the instance clock."""
    if value is None:
        return ""
    return value.replace(tzinfo=UTC).astimezone(ZoneInfo(zone)).strftime("%Y-%m-%d %H:%M")


def _check(destination: Destination, zone: str) -> str:
    if destination.checked_at is None:
        return "Pendiente"
    if destination.check_error:
        return f"Error: {destination.check_error}"
    return f"Comprobado {_when(destination.checked_at, zone)}"


def _user_facing(error: BackupError) -> UserFacingException:
    if isinstance(error, BackupPermissionError):
        text = "Solo un super admin puede gestionar las copias de seguridad."
    elif isinstance(error, DestinationNotFoundError):
        text = "Ese destino ya no existe."
    elif isinstance(error, DestinationInUseError):
        text = "Ese destino se usa para la base o para los vídeos: quita antes esa marca."
    elif isinstance(error, InvalidDestinationError) and "already exists" in str(error):
        text = "Ya existe un destino con ese nombre."
    elif isinstance(error, InvalidDestinationError) and "absolute" in str(error):
        text = "La carpeta tiene que ser una ruta absoluta, que empiece por «/»."
    elif isinstance(error, InvalidDestinationError):
        text = "El destino necesita un nombre."
    elif isinstance(error, CopyNotFoundError):
        text = "Esa copia ya no está en la lista."
    elif isinstance(error, CopyRunningError):
        text = "Esa copia, o una de su cadena, se está haciendo ahora: espera a que termine."
    elif isinstance(error, NotLastCopyError):
        text = (
            "De una cadena de vídeos solo se puede borrar la última copia: las más nuevas la necesitan. "
            "Para borrar la cadena entera, selecciona su copia completa."
        )
    else:
        text = "No se pudo guardar el destino."
    return UserFacingException(text)


@dataclass
class DestinationRow:
    id: Annotated[str, Hidden()] = ""
    name: Annotated[str, Label("Nombre")] = ""
    folder: Annotated[str, Label("Carpeta")] = ""
    for_database: Annotated[bool, Label("Para la base")] = False
    for_videos: Annotated[bool, Label("Para vídeos")] = False
    check: Annotated[str, Label("Comprobación")] = ""


@title("Editar destino")
@dataclass
class DestinationEditor:
    id: Annotated[str, Hidden(), HiddenInEditor()] = ""
    name: Annotated[str, Label("Nombre"), Required(), Length(min=1, max=100)] = ""
    folder: Annotated[str, Label("Carpeta"), Required(), Length(min=1, max=500), Help(_FOLDER_HELP)] = ""
    for_database: Annotated[
        bool, Label("Para la base"), Help("Las copias de la base van aquí. Solo un destino puede tenerlo.")
    ] = False
    for_videos: Annotated[
        bool, Label("Para vídeos"), Help("Las copias de vídeos van aquí. Solo un destino puede tenerlo.")
    ] = False


@title("Nuevo destino")
@dataclass
class NewDestinationForm:
    name: Annotated[str, Label("Nombre"), Required(), Length(min=1, max=100)] = ""
    folder: Annotated[str, Label("Carpeta"), Required(), Length(min=1, max=500), Help(_FOLDER_HELP)] = ""
    for_database: Annotated[bool, Label("Para la base")] = False
    for_videos: Annotated[bool, Label("Para vídeos")] = False


@ui(DESTINATIONS_ROUTE)
@title("Destinos de copias")
@eyes_only(roles=[Role.SUPER_ADMIN.value])
class DestinationsListing(
    Listing[DestinationRow],
    Editable[DestinationEditor, str],
    Creatable[NewDestinationForm, str],
    Deletable[str],
):
    """The folders copies are written to (decision 38a), with the worker's last check of each."""

    def search(self, request: SearchRequest, http=None) -> ListingData:
        zone = _clock()
        with _open_backup_services() as services:
            try:
                destinations = services.destinations.list(backoffice_actor())
            except BackupError as error:
                raise _user_facing(error) from None
        return ListingData.of(
            DestinationRow(
                id=str(destination.id),
                name=destination.name,
                folder=destination.folder,
                for_database=destination.for_database,
                for_videos=destination.for_videos,
                check=_check(destination, zone),
            )
            for destination in destinations
        )

    def edit(self, id, http=None) -> DestinationEditor:
        destination = self._get(id)
        return DestinationEditor(
            id=str(destination.id),
            name=destination.name,
            folder=destination.folder,
            for_database=destination.for_database,
            for_videos=destination.for_videos,
        )

    def save(self, editor: DestinationEditor, http=None) -> str:
        return self._save(editor.name, editor.folder, editor.for_database, editor.for_videos, UUID(editor.id))

    def creation_form(self, http=None) -> NewDestinationForm:
        return NewDestinationForm()

    def create(self, form: NewDestinationForm, http=None) -> str:
        return self._save(form.name, form.folder, form.for_database, form.for_videos, None)

    def delete_all_by_id(self, selected_ids: list, http=None) -> None:
        with _open_backup_services() as services:
            actor = backoffice_actor()
            for selected in selected_ids:
                try:
                    services.destinations.delete(actor, UUID(str(selected)))
                except BackupError as error:
                    raise _user_facing(error) from None

    def _save(self, name, folder, for_database, for_videos, destination_id: UUID | None) -> str:
        with _open_backup_services() as services:
            try:
                saved = services.destinations.save(
                    backoffice_actor(), name, folder, bool(for_database), bool(for_videos), destination_id
                )
            except BackupError as error:
                raise _user_facing(error) from None
        return str(saved.id)

    def _get(self, id) -> Destination:
        with _open_backup_services() as services:
            try:
                found = {str(item.id): item for item in services.destinations.list(backoffice_actor())}
            except BackupError as error:
                raise _user_facing(error) from None
        if str(id) not in found:
            raise _user_facing(DestinationNotFoundError(str(id)))
        return found[str(id)]


_STATUS = {
    BackupStatus.RUNNING: "En curso",
    BackupStatus.COMPLETED: "Completada",
    BackupStatus.FAILED: "Fallida",
    BackupStatus.DELETING: "Borrando",
}


def _kind(copy: BackupCopy) -> str:
    if copy.kind == BackupKind.DATABASE:
        return "Base"
    return "Vídeos, completa" if is_full(copy) else "Vídeos, incremental"


def _status(copy: BackupCopy) -> str:
    if copy.status == BackupStatus.DELETING and copy.error:
        return f"Error al borrar: {copy.error}"
    if copy.status == BackupStatus.FAILED and copy.error:
        return f"Fallida: {copy.error}"
    return _STATUS[copy.status]


def _size(value: int | None) -> str:
    if value is None:
        return ""
    size = float(value)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            break
        size /= 1024
    text = f"{size:.0f}" if unit == "B" else f"{size:.1f}".replace(".", ",")
    return f"{text} {unit}"


@dataclass
class CopyRow:
    # Shown: Mateu leaves the id out only when rows open by click (finding 2026-12-08-mateu-listing-id-column).
    id: str = ""
    started: Annotated[str, Label("Fecha")] = ""
    kind: Annotated[str, Label("Tipo")] = ""
    destination: Annotated[str, Label("Destino")] = ""
    size: Annotated[str, Label("Tamaño")] = ""
    status: Annotated[str, Label("Estado")] = ""
    dump: Annotated[str, Label("Su base")] = ""
    chain: Annotated[str, Label("Cadena")] = ""
    restore: Annotated[str, Label("Para restaurar (en el worker)")] = ""


def copy_row(view: CopyView, zone: str) -> CopyRow:
    copy = view.copy
    return CopyRow(
        id=str(copy.id),
        started=_when(copy.started_at, zone),
        kind=_kind(copy),
        destination=copy.destination_name,
        size=_size(copy.size_bytes),
        status=_status(copy),
        dump=_STATUS[view.dump.status] if view.dump is not None else "",
        chain=str(copy.chain_id)[:8] if copy.chain_id else "",
        restore=restore_command(copy),
    )


@ui(COPIES_ROUTE)
@title("Copias de seguridad")
@eyes_only(roles=[Role.SUPER_ADMIN.value])
class CopiesListing(Listing[CopyRow], Deletable[str]):
    """Every copy, newest first, with the command that restores it (answers of 2026-12-08).

    Deleting a full videos copy takes its whole chain; the rules and their messages are in ``plan_deletion``.
    """

    def search(self, request: SearchRequest, http=None) -> ListingData:
        zone = _clock()
        with _open_backup_services() as services:
            try:
                views = services.copies.list(backoffice_actor())
            except BackupError as error:
                raise _user_facing(error) from None
        rows = [copy_row(view, zone) for view in views]
        text = (request.search_text or "").strip().lower()
        if text:
            rows = [row for row in rows if text in f"{row.kind} {row.destination} {row.status} {row.started}".lower()]
        return ListingData.of(rows)

    def delete_all_by_id(self, selected_ids: list, http=None) -> None:
        with _open_backup_services() as services:
            try:
                services.copies.delete(backoffice_actor(), [UUID(str(selected)) for selected in selected_ids])
            except BackupError as error:
                raise _user_facing(error) from None
