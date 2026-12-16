"""Change a clip's thumbnail: the request (API) and its making (worker) (B-074, decision 36)."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import BinaryIO
from uuid import UUID, uuid4

from app.modules.media.domain.events import ThumbnailChangeRequested, ThumbnailFailed, ThumbnailUpdated
from app.modules.media.domain.jobs import ExtractThumbnail, NormalizeThumbnail
from app.modules.media.domain.media import PermanentProcessingError
from app.modules.videos.public import ClipProcessing, ClipState, VideoProcessingStatus
from app.modules.media.domain.ports import VideoStorage, VideoTranscoder
from app.modules.media.domain.thumbnails import ThumbnailError, thumbnail_file
from app.shared.domain.actor import Actor, Role, has_role_at_least
from app.shared.domain.audit import AuditEntry, AuditLog
from app.shared.domain.jobs import PermanentJobError
from app.shared.domain.messaging import Outbox
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)

AUDIT_ACTION = "media.thumbnail.change"
TEMPORARY_FAILURE = "No se pudo crear la miniatura. Prueba otra vez más tarde."


class ThumbnailRequestError(Exception):
    """Base of the errors of a thumbnail request; ``str(error)`` is the message the API answers."""


class ThumbnailClipNotFoundError(ThumbnailRequestError):
    def __init__(self) -> None:
        super().__init__("Video not found")


class ThumbnailPermissionError(ThumbnailRequestError):
    def __init__(self) -> None:
        super().__init__("Only the owner or an admin can change the thumbnail")


class ThumbnailClipNotReadyError(ThumbnailRequestError):
    def __init__(self) -> None:
        super().__init__("The video is not processed yet")


class ThumbnailInstantError(ThumbnailRequestError):
    def __init__(self, duration: float) -> None:
        super().__init__(f"at_seconds must be between 0 and {duration:g}")


@dataclass(frozen=True)
class ThumbnailRequested:
    request_id: UUID


class RequestThumbnail:
    """Ask for a new thumbnail: a frame of the clip, an uploaded image, or the default back.

    Why it exists:
        The work is the worker's (decision 36); here the request is saved, the
        clip becomes «pending» and ``media.thumbnail.requested`` starts the flow,
        all in one commit. Each request gets an id: only the last one asked for
        is put in place, so a newer request wins over one still running. The
        current thumbnail stays until the new one is ready. An admin acting on
        someone else's clip is audited (plan answer).

    Raises:
        ThumbnailClipNotFoundError: no such clip.
        ThumbnailPermissionError: not the owner nor an admin.
        ThumbnailClipNotReadyError: the clip is not «ready» (no duration, no frames yet).
        ThumbnailInstantError: ``at_seconds`` is not between 0 and the duration.
        ImageTooLargeError, UnsupportedImageError: from the storage, for an upload.
    """

    def __init__(
        self,
        clips: ClipProcessing,
        storage: VideoStorage,
        outbox: Outbox,
        unit_of_work: UnitOfWork,
        audit: AuditLog,
        default_at_seconds: Callable[[], float],
        max_image_bytes: Callable[[], int],
    ) -> None:
        self.clips = clips
        self.storage = storage
        self.outbox = outbox
        self.unit_of_work = unit_of_work
        self.audit = audit
        self.default_at_seconds = default_at_seconds
        self.max_image_bytes = max_image_bytes

    def at_instant(self, video_id: UUID, actor: Actor, at_seconds: float) -> ThumbnailRequested:
        video = self._allowed(video_id, actor)
        if not 0 <= at_seconds <= (video.duration_seconds or 0):
            raise ThumbnailInstantError(video.duration_seconds or 0)
        return self._request(video, actor, "instant", at_seconds=at_seconds)

    def from_image(self, video_id: UUID, actor: Actor, image: BinaryIO) -> ThumbnailRequested:
        video = self._allowed(video_id, actor)
        request_id = uuid4()
        upload = self.storage.save_thumbnail_upload(video_id, request_id, image, self.max_image_bytes())
        try:
            return self._request(video, actor, "image", upload=upload, request_id=request_id)
        except Exception:
            self.storage.discard_thumbnail_work(video_id, request_id, upload)
            raise

    def reset(self, video_id: UUID, actor: Actor) -> ThumbnailRequested:
        """Back to the default: the frame at the instant of «Configuración» › Miniaturas."""
        video = self._allowed(video_id, actor)
        return self._request(video, actor, "default", at_seconds=self.default_at_seconds())

    def _allowed(self, video_id: UUID, actor: Actor) -> ClipState:
        video = self.clips.state(video_id)
        if video is None:
            raise ThumbnailClipNotFoundError()
        if actor.id != video.owner_id and not has_role_at_least(actor.role, Role.ADMIN):
            raise ThumbnailPermissionError()
        if video.processing_status != VideoProcessingStatus.READY:
            raise ThumbnailClipNotReadyError()
        return video

    def _request(self, video: ClipState, actor: Actor, source: str, *, at_seconds=None, upload=None, request_id=None):
        request_id = request_id or uuid4()
        self.clips.request_thumbnail(video.id, request_id)
        self.outbox.add(
            ThumbnailChangeRequested(clip_id=video.id, request_id=request_id, at_seconds=at_seconds, upload=upload)
        )
        if actor.id != video.owner_id:
            self.audit.record(
                AuditEntry(
                    actor_id=actor.id,
                    actor_name=actor.display_name,
                    action=AUDIT_ACTION,
                    entity_type="video",
                    entity_id=str(video.id),
                    metadata={"source": source, **({"at_seconds": at_seconds} if at_seconds is not None else {})},
                )
            )
        self.unit_of_work.commit()
        logger.info("Thumbnail change requested video_id=%s request_id=%s source=%s", video.id, request_id, source)
        return ThumbnailRequested(request_id)


@dataclass(frozen=True)
class ThumbnailServices:
    clips: ClipProcessing
    storage: VideoStorage
    transcoder: VideoTranscoder
    outbox: Outbox
    unit_of_work: UnitOfWork


class ChangeThumbnailHandler:
    """The one step of «cambio de miniatura»: make the new thumbnail and put it in place.

    Why it exists:
        A request that is no longer the last (a newer one came, or the clip is
        gone) does nothing, so the order may run twice or late without harm.
        The new file is made apart and moved in only after the database agrees
        it is still the last request. A failure that retrying will not fix (an
        image FFmpeg cannot read, a missing original) marks the change «failed»
        at once; any other is retried, and marks it «failed» on the last attempt.
        The previous thumbnail stays in both cases.

    Raises:
        PermanentJobError: the change cannot be made.
        Any other error, which the orchestrator retries.
    """

    def __init__(self, open_services: Callable[[], AbstractContextManager[ThumbnailServices]]) -> None:
        self.open_services = open_services

    def execute(self, order: ExtractThumbnail | NormalizeThumbnail) -> None:
        upload = getattr(order, "upload", None)
        with self.open_services() as services:
            video = services.clips.state(order.clip_id)
            if video is None or video.thumbnail_request_id != order.request_id:
                services.storage.discard_thumbnail_work(order.clip_id, order.request_id, upload)
                return  # the clip is gone, or a newer request replaced this one
            work = services.storage.thumbnail_work_path(order.clip_id, order.request_id)
            try:
                self._make(services, order, upload, work)
            except (ThumbnailError, PermanentProcessingError) as error:
                reason = str(error) if isinstance(error, ThumbnailError) else "El vídeo original no se puede leer."
                self._fail(services, order, upload, reason)
                raise PermanentJobError(reason) from error
            except Exception:
                if order.last_attempt:
                    self._fail(services, order, upload, TEMPORARY_FAILURE)
                raise
            # The database first: if a newer request arrived meanwhile, this file is not moved in.
            version = services.clips.finish_thumbnail(order.clip_id, order.request_id, thumbnail_file(order.clip_id))
            if version is None:
                services.unit_of_work.commit()
                services.storage.discard_thumbnail_work(order.clip_id, order.request_id, upload)
                return
            services.storage.install_thumbnail(order.clip_id, work)
            services.clips.measure_files(order.clip_id, services.storage.size_of)
            services.outbox.add(ThumbnailUpdated(clip_id=order.clip_id, request_id=order.request_id, version=version))
            services.unit_of_work.commit()
            services.storage.discard_thumbnail_work(order.clip_id, order.request_id, upload)
            logger.info("Thumbnail changed video_id=%s request_id=%s version=%s", order.clip_id, order.request_id, version)

    def _make(self, services: ThumbnailServices, order, upload: str | None, work) -> None:
        if upload is None:
            services.transcoder.extract_thumbnail(order.clip_id, order.at_seconds, work)
            return
        source = services.storage.upload_path(upload)
        if source is None:
            raise ThumbnailError("La imagen subida ya no está.")
        services.transcoder.normalize_image(source, work)

    def _fail(self, services: ThumbnailServices, order, upload: str | None, reason: str) -> None:
        if services.clips.fail_thumbnail(order.clip_id, order.request_id, reason):
            services.outbox.add(ThumbnailFailed(clip_id=order.clip_id, request_id=order.request_id, error=reason))
        services.unit_of_work.commit()
        services.storage.discard_thumbnail_work(order.clip_id, order.request_id, upload)
        logger.warning("Thumbnail change failed video_id=%s request_id=%s reason=%s", order.clip_id, order.request_id, reason)
