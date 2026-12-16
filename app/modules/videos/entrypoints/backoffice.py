"""Backoffice screens of videos (Mateu views, step 1.3c-2)."""

from dataclasses import dataclass, field
from enum import Enum
from typing import Annotated
from uuid import UUID

from mateu_ui.uidl import (
    Deletable,
    Filterable,
    Label,
    Listing,
    ListingData,
    Message,
    Navigable,
    Searchable,
    SearchRequest,
    SortSpec,
    UserFacingException,
    eyes_only,
    list_toolbar_button,
    title,
    ui,
)

from app.modules.access.public import describe_rule
from app.modules.media.public import (
    ClipFiles,
    RetryProcessingError,
    VideoAlreadyProcessedError,
    VideoNotFailedError,
)
from app.modules.videos.application.errors import VideoNotFoundError, VideoPermissionError
from app.modules.videos.application.list_videos import ListVideosQuery
from app.modules.accounts.public import UserName
from app.modules.videos.entrypoints.clip_labels import ClipLabels, ReadClipLabels
from app.modules.videos.domain.video import Video, VideoProcessingStatus
from app.shared.domain.actor import Role
from app.shared.entrypoints.backoffice import backoffice_actor, require_super_admin, size_text

VIDEOS_ROUTE = "videos"
ADMIN_ROLES = [Role.ADMIN.value, Role.SUPER_ADMIN.value]

STATUS_LABELS = {
    VideoProcessingStatus.PENDING: "Pendiente",
    VideoProcessingStatus.PROCESSING: "Procesando",
    VideoProcessingStatus.READY: "Listo",
    VideoProcessingStatus.FAILED: "Fallido",
}


def _open_videos_services():
    # Imported here so this module can be imported (and its views registered) without a database.
    from app.modules.videos.wiring import open_videos_services

    return open_videos_services()


class StatusChoice(Enum):
    """``VideoProcessingStatus`` as the screen shows it (Mateu uses ``__str__`` as the option text)."""

    PENDING = "pending"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"

    def __str__(self) -> str:
        return STATUS_LABELS[VideoProcessingStatus(self.value)]


@dataclass
class VideoRow:
    id: str = ""
    title: Annotated[str, Label("Título")] = ""
    owner: Annotated[str, Label("Dueño")] = ""
    status: Annotated[str, Label("Estado")] = ""
    duration: Annotated[str, Label("Duración")] = ""
    size: Annotated[str, Label("Tamaño")] = ""
    favorites: Annotated[int, Label("Favoritos")] = 0
    uploaded: Annotated[str, Label("Subido")] = ""


# What each column sorts by when its title is pressed; «Dueño» and «Estado» have no order in the listing.
SORT_FIELDS = {
    "title": "title",
    "duration": "duration_seconds",
    "size": "storage_bytes",
    "favorites": "favorite_count",
    "uploaded": "created_at",
}


@dataclass
class VideoFilters:
    status: Annotated[StatusChoice | None, Label("Estado")] = None


@dataclass
class ClipRuleRow:
    subject: Annotated[str, Label("Quién")] = ""
    effect: Annotated[str, Label("Efecto")] = ""
    action: Annotated[str, Label("Acción")] = ""


@dataclass
class VariantRow:
    variant: Annotated[str, Label("Variante")] = ""
    resolution: Annotated[str, Label("Resolución")] = ""
    codec: Annotated[str, Label("Códec")] = ""
    size: Annotated[str, Label("Tamaño")] = ""


@title("Vídeo")
@dataclass
class VideoDetail:
    title: Annotated[str, Label("Título")] = ""
    description: Annotated[str, Label("Descripción")] = ""
    owner: Annotated[str, Label("Dueño")] = ""
    status: Annotated[str, Label("Estado")] = ""
    original_filename: Annotated[str, Label("Fichero original")] = ""
    resolution: Annotated[str, Label("Resolución")] = ""
    duration: Annotated[str, Label("Duración")] = ""
    space: Annotated[str, Label("Espacio ocupado")] = ""
    favorites: Annotated[int, Label("Favoritos")] = 0
    categories: Annotated[str, Label("Categorías")] = ""
    tags: Annotated[str, Label("Tags")] = ""
    uploaded: Annotated[str, Label("Subido")] = ""
    last_error: Annotated[str, Label("Último error de procesado")] = ""
    variants: Annotated[list[VariantRow], Label("Variantes")] = field(default_factory=list)
    # Read only: they are managed in «Reglas de acceso» (finding 2026-11-28-mateu-boton-detalle).
    access_rules: Annotated[list[ClipRuleRow], Label("Reglas de acceso del vídeo")] = field(default_factory=list)


def _when(value) -> str:
    return value.strftime("%Y-%m-%d %H:%M") if value else ""


def _duration(seconds: float | None) -> str:
    if seconds is None:
        return ""
    total = int(round(seconds))
    return f"{total // 60}:{total % 60:02d}"


def _space(video: Video) -> str:
    return size_text(video.storage_bytes) or "—"  # not measured yet: ``app media measure-files``


def _owner(video: Video, owners: dict[UUID, UserName]) -> str:
    return owners[video.owner_id].username if video.owner_id in owners else str(video.owner_id)


def _row(video: Video, owners: dict[UUID, UserName]) -> VideoRow:
    return VideoRow(
        id=str(video.id),
        title=video.title,
        owner=_owner(video, owners),
        status=STATUS_LABELS[video.processing_status],
        duration=_duration(video.duration_seconds),
        size=_space(video),
        favorites=video.favorite_count,
        uploaded=_when(video.created_at),
    )


def _detail(video: Video, files: ClipFiles, labels: ClipLabels) -> VideoDetail:
    error = files.latest_error
    return VideoDetail(
        title=video.title,
        description=video.description,
        owner=_owner(video, labels.owners),
        status=STATUS_LABELS[video.processing_status],
        original_filename=video.original_filename,
        resolution=f"{video.width}×{video.height}" if video.width and video.height else "",
        duration=_duration(video.duration_seconds),
        space=_space(video),
        favorites=video.favorite_count,
        categories=", ".join(category.name for category in labels.categories(video)),
        tags=", ".join(tag.name for tag in labels.tags(video)),
        uploaded=_when(video.created_at),
        last_error=f"{error.error_type}: {error.error_message} ({_when(error.created_at)})" if error else "",
        variants=[
            VariantRow(
                variant=variant.variant_type.value,
                resolution=f"{variant.width}×{variant.height}",
                codec=variant.codec,
                size=size_text(variant.size_bytes),
            )
            for variant in files.variants
        ],
    )


def _retry_message(error: RetryProcessingError) -> str:
    if isinstance(error, VideoAlreadyProcessedError):
        return "ya está listo"
    if isinstance(error, VideoNotFailedError):
        return "aún se está procesando"
    return "ya no existe"


@ui(VIDEOS_ROUTE)
@title("Vídeos")
@eyes_only(roles=ADMIN_ROLES)
class VideosListing(
    Listing[VideoRow],
    Searchable,
    Filterable[VideoFilters],
    Navigable[VideoDetail, str],
    Deletable[str],
):
    """Every clip, whatever its state; reprocessing and deleting are for super admins (as in the API)."""

    def search(self, request: SearchRequest, http=None) -> ListingData:
        """One page straight from the database (there can be many clips)."""
        filters = self.filters(request)
        status = getattr(filters, "status", None)
        pageable = request.pageable
        sort = next((spec for spec in pageable.sort if spec.field in SORT_FIELDS), SortSpec("uploaded", descending=True))
        query = ListVideosQuery(
            title=(request.search_text or "").strip() or None,
            processing_status=VideoProcessingStatus(StatusChoice(status).value) if status else None,
            sort_by=SORT_FIELDS[sort.field],
            sort_direction="desc" if sort.descending else "asc",
            limit=pageable.size,
            offset=pageable.page * pageable.size,
        )
        actor = backoffice_actor()
        with _open_videos_services() as services:
            result = services.list_videos.execute(query, actor)
            owners = services.users.read({video.owner_id for video in result.items})
        return ListingData(rows=[_row(video, owners) for video in result.items], total_elements=result.total)

    def view(self, id, http=None) -> VideoDetail:
        actor = backoffice_actor()
        with _open_videos_services() as services:
            try:
                video = services.get_video.execute(UUID(str(id)), actor)
            except (VideoNotFoundError, VideoPermissionError, ValueError):
                raise UserFacingException("Ese vídeo ya no existe.") from None
            rules = services.rules.of_clip(actor, video.id)
            files = services.files.read([video.id]).get(video.id, ClipFiles())
            labels = ReadClipLabels(services.users, services.catalog).read([video])
        detail = _detail(video, files, labels)
        detail.access_rules = [
            ClipRuleRow(subject=text.subject, effect=text.effect, action=text.action)
            for text in map(describe_rule, rules)
        ]
        return detail

    @list_toolbar_button("Reprocesar", confirmation_required=True)
    def retry_processing(self, rows: list[VideoRow]):
        """Queue the selected clips again; one that cannot be reprocessed does not stop the others."""
        actor = backoffice_actor()
        require_super_admin(actor, "reprocesar vídeos")
        queued, problems = 0, []
        with _open_videos_services() as services:
            for row in rows:
                try:
                    services.retry_processing.execute(UUID(row.id), actor)
                    queued += 1
                except RetryProcessingError as error:
                    problems.append(f"«{row.title}»: {_retry_message(error)}")
        if problems:
            raise UserFacingException(f"En cola: {queued}. Sin reprocesar: " + "; ".join(problems) + ".")
        return Message(f"En cola para reprocesar: {queued}.")

    def delete_all_by_id(self, selected_ids: list, http=None) -> None:
        actor = backoffice_actor()
        require_super_admin(actor, "borrar vídeos")
        with _open_videos_services() as services:
            for raw_id in selected_ids:
                try:
                    services.delete_video.execute(UUID(str(raw_id)), actor)
                except VideoNotFoundError:
                    continue
