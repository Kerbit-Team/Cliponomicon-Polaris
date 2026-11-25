"""Backoffice screens of videos (Mateu views, step 1.3c-2)."""

from dataclasses import dataclass, field
from enum import Enum
from typing import Annotated
from uuid import UUID

from mateu_ui.core.request_context import current_request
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
    UserFacingException,
    eyes_only,
    list_toolbar_button,
    title,
    ui,
)

from app.modules.media.public import (
    ProcessingQueueUnavailableError,
    RetryProcessingError,
    VideoAlreadyProcessedError,
    VideoProcessingStatus,
)
from app.modules.videos.application.errors import VideoNotFoundError, VideoPermissionError
from app.modules.videos.application.list_videos import ListVideosQuery
from app.modules.videos.domain.video import Video
from app.shared.domain.actor import Actor, Role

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


class VisibilityChoice(Enum):
    PUBLIC = "public"
    REGISTERED = "registered"

    def __str__(self) -> str:
        return "Pública" if self is VisibilityChoice.PUBLIC else "Solo registrados"


@dataclass
class VideoRow:
    id: str = ""
    title: Annotated[str, Label("Título")] = ""
    owner: Annotated[str, Label("Dueño")] = ""
    status: Annotated[str, Label("Estado")] = ""
    visibility: Annotated[str, Label("Visibilidad")] = ""
    duration: Annotated[str, Label("Duración")] = ""
    favorites: Annotated[int, Label("Favoritos")] = 0
    uploaded: Annotated[str, Label("Subido")] = ""


@dataclass
class VideoFilters:
    status: Annotated[StatusChoice | None, Label("Estado")] = None
    visibility: Annotated[VisibilityChoice | None, Label("Visibilidad")] = None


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
    visibility: Annotated[str, Label("Visibilidad")] = ""
    original_filename: Annotated[str, Label("Fichero original")] = ""
    resolution: Annotated[str, Label("Resolución")] = ""
    duration: Annotated[str, Label("Duración")] = ""
    favorites: Annotated[int, Label("Favoritos")] = 0
    categories: Annotated[str, Label("Categorías")] = ""
    tags: Annotated[str, Label("Tags")] = ""
    uploaded: Annotated[str, Label("Subido")] = ""
    last_error: Annotated[str, Label("Último error de procesado")] = ""
    variants: Annotated[list[VariantRow], Label("Variantes")] = field(default_factory=list)


def _when(value) -> str:
    return value.strftime("%Y-%m-%d %H:%M") if value else ""


def _duration(seconds: float | None) -> str:
    if seconds is None:
        return ""
    total = int(round(seconds))
    return f"{total // 60}:{total % 60:02d}"


def _size(size_bytes: int) -> str:
    return f"{size_bytes / (1024 * 1024):.1f} MB"


def _visibility(video: Video) -> str:
    return str(VisibilityChoice.REGISTERED if video.is_registered_only else VisibilityChoice.PUBLIC)


def _owner(video: Video) -> str:
    return video.owner.username if video.owner is not None else str(video.owner_id)


def _row(video: Video) -> VideoRow:
    return VideoRow(
        id=str(video.id),
        title=video.title,
        owner=_owner(video),
        status=STATUS_LABELS[video.processing_status],
        visibility=_visibility(video),
        duration=_duration(video.duration_seconds),
        favorites=video.favorite_count,
        uploaded=_when(video.created_at),
    )


def _detail(video: Video) -> VideoDetail:
    error = video.latest_processing_error
    return VideoDetail(
        title=video.title,
        description=video.description,
        owner=_owner(video),
        status=STATUS_LABELS[video.processing_status],
        visibility=_visibility(video),
        original_filename=video.original_filename,
        resolution=f"{video.width}×{video.height}" if video.width and video.height else "",
        duration=_duration(video.duration_seconds),
        favorites=video.favorite_count,
        categories=", ".join(category.name for category in video.categories),
        tags=", ".join(tag.name for tag in video.tags),
        uploaded=_when(video.created_at),
        last_error=f"{error.error_type}: {error.error_message} ({_when(error.created_at)})" if error else "",
        variants=[
            VariantRow(
                variant=variant.variant_type.value,
                resolution=f"{variant.width}×{variant.height}",
                codec=variant.codec,
                size=_size(variant.size_bytes),
            )
            for variant in video.variants
        ],
    )


def _actor() -> Actor:
    """Who is acting, from the identity the backoffice middleware set on this request.

    Why it exists:
        ``videos`` must not depend on ``accounts``. The middleware reads the
        user from the database on every request, so the role is current.
    """
    request = current_request()
    principal = request.principal if request is not None else None
    claims = dict(principal.claims or {}) if principal is not None else {}
    roles = principal.roles if principal is not None else ()
    if not claims.get("sub") or not roles:
        raise UserFacingException("Tu sesión ya no es válida. Vuelve a entrar.")
    return Actor(id=UUID(claims["sub"]), role=Role(roles[0]), name=principal.name)


def _require_super_admin(actor: Actor, what: str) -> None:
    if actor.role != Role.SUPER_ADMIN:
        raise UserFacingException(f"Solo un super admin puede {what}.")


def _retry_message(error: RetryProcessingError) -> str:
    if isinstance(error, VideoAlreadyProcessedError):
        return "ya está listo"
    if isinstance(error, ProcessingQueueUnavailableError):
        return "la cola no responde; el vídeo queda pendiente"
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
        visibility = getattr(filters, "visibility", None)
        pageable = request.pageable
        query = ListVideosQuery(
            title=(request.search_text or "").strip() or None,
            processing_status=VideoProcessingStatus(StatusChoice(status).value) if status else None,
            registered_only=None if not visibility else VisibilityChoice(visibility) is VisibilityChoice.REGISTERED,
            limit=pageable.size,
            offset=pageable.page * pageable.size,
        )
        actor = _actor()
        with _open_videos_services() as services:
            result = services.list_videos.execute(query, actor)
        return ListingData(rows=[_row(video) for video in result.items], total_elements=result.total)

    def view(self, id, http=None) -> VideoDetail:
        actor = _actor()
        with _open_videos_services() as services:
            try:
                video = services.get_video.execute(UUID(str(id)), actor)
            except (VideoNotFoundError, VideoPermissionError, ValueError):
                raise UserFacingException("Ese vídeo ya no existe.") from None
        return _detail(video)

    @list_toolbar_button("Reprocesar", confirmation_required=True)
    def retry_processing(self, rows: list[VideoRow]):
        """Queue the selected clips again; one that cannot be reprocessed does not stop the others."""
        actor = _actor()
        _require_super_admin(actor, "reprocesar vídeos")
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
        actor = _actor()
        _require_super_admin(actor, "borrar vídeos")
        with _open_videos_services() as services:
            for raw_id in selected_ids:
                try:
                    services.delete_video.execute(UUID(str(raw_id)), actor)
                except VideoNotFoundError:
                    continue
