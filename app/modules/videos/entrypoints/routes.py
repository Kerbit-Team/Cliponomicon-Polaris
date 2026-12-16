import hashlib
import json
from datetime import datetime, timedelta
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import TypeAdapter, ValidationError

from app.modules.access.public import (
    AccessPermissionError,
    Action,
    LinkGrant,
    LinkUnavailableError,
    OpenLinks,
    DuplicateRuleError,
    RuleNotFoundError,
    UnknownUserError,
)
from app.modules.videos.application.clip_access_rules import ClipAccessRules
from app.modules.videos.application.linked_video import GetLinkedVideo

from app.shared.wiring import (
    get_current_actor,
    get_idempotency_repository,
    get_optional_current_actor,
    require_super_admin_actor,
)
from app.shared.domain.actor import Actor
from app.modules.videos.application.delete_video import DeleteVideo
from app.modules.accounts.public import UserNames
from app.modules.catalog.public import ReadCatalog
from app.modules.videos.entrypoints.clip_labels import ReadClipLabels
from app.modules.media.public import (
    ClipFiles,
    FilesOfClips,
    RetryProcessingError,
    RetryVideoNotFoundError,
    RetryVideoProcessing,
    VideoAlreadyProcessedError,
    VideoDurationTooLongError,
    VideoDurationTooShortError,
    VideoFileEmptyError,
    VideoFileTooLargeError,
    VideoFileTooSmallError,
    VideoNotFailedError,
    VideoUnsupportedMimeTypeError,
    VideoUploadError,
)
from app.modules.videos.application.errors import (
    UnknownCatalogReferencesError,
    VideoNotFoundError,
    VideoPermissionError,
)
from app.modules.videos.application.get_video import GetVideo
from app.modules.videos.application.list_favorites import ListFavorites
from app.modules.videos.application.list_videos import ListVideos, ListVideosQuery
from app.modules.videos.application.upload_video import UploadVideo, UploadVideoCommand
from app.modules.videos.application.update_video import UpdateVideo, UpdateVideoCommand
from app.modules.videos.domain.ports import (
    VIDEO_LIST_DEFAULT_SORT_BY,
    VIDEO_LIST_DEFAULT_SORT_DIRECTION,
    VIDEO_LIST_SORT_DIRECTIONS,
    VIDEO_LIST_SORT_FIELDS,
    InteractionsOfClips,
)
from app.modules.videos.domain.video import Video
from app.modules.discovery.public import DailyCarousel
from app.modules.videos.entrypoints.schemas import (
    AccessRuleRequest,
    CarouselResponse,
    AccessRuleResponse,
    LinkedVideoResponse,
    VideoDetailResponse,
    VideoListResponse,
    VideoUpdateRequest,
)
from app.modules.videos.wiring import (
    get_clip_access_rules,
    get_daily_carousel,
    get_delete_video,
    get_grant_of_link,
    get_link_opener,
    get_linked_video,
    get_get_video,
    get_files_of_clips,
    get_interactions_of_clips,
    get_list_favorites,
    get_list_videos,
    get_retry_video_processing,
    get_read_catalog,
    get_upload_video,
    get_user_names,
    get_update_video,
)
from app.shared.infrastructure.idempotency import IdempotencyRepository
from app.shared.infrastructure.logging import get_logger
from app.modules.settings.public import read_settings
from app.modules.videos.public import VideosSettings


router = APIRouter(tags=["videos"])
# «Mis favoritos» answers with clips, so it lives here, but keeps the path of interactions (B-099).
favorites_router = APIRouter(prefix="/interactions", tags=["interactions"])
logger = get_logger(__name__)
VIDEO_UPLOAD_IDEMPOTENCY_SCOPE = "videos.upload"
# An upload that has not finished by then died with its process; it counts once the file has reached the API.
ABANDONED_UPLOAD_AFTER = timedelta(minutes=15)
VIDEO_FILTER_DATE_FORMAT = "%d/%m/%Y"


class ClipDetails:
    """The clips as the API returns them.

    Why it exists:
        What ``interactions``, ``media``, ``catalog`` and ``accounts`` know of
        the clips is read all at once for the whole answer, not once per clip (B-100). It does not check
        the ACL: give it clips the user may see.
    """

    def __init__(self, interactions: InteractionsOfClips, files: FilesOfClips, labels: ReadClipLabels) -> None:
        self.interactions = interactions
        self.files = files
        self.labels = labels

    def of(self, videos: list[Video], current_user: Actor | None) -> list[VideoDetailResponse]:
        video_ids = [video.id for video in videos]
        read = self.interactions.read(video_ids, current_user.id if current_user is not None else None)
        files = self.files.read(video_ids)
        labels = self.labels.read(videos)
        return [
            VideoDetailResponse.from_domain(
                video,
                labels,
                current_user=current_user,
                is_favorite=video.id in read.favorite_ids,
                reaction_counts=read.reaction_counts.get(video.id, {}),
                comment_count=read.comment_counts.get(video.id, 0),
                seen_at_by_video=read.seen_at,
                files=files.get(video.id, ClipFiles()),
            )
            for video in videos
        ]


def get_clip_labels(
    users: UserNames = Depends(get_user_names), catalog: ReadCatalog = Depends(get_read_catalog)
) -> ReadClipLabels:
    return ReadClipLabels(users, catalog)


def get_clip_details(
    interactions: InteractionsOfClips = Depends(get_interactions_of_clips),
    files: FilesOfClips = Depends(get_files_of_clips),
    labels: ReadClipLabels = Depends(get_clip_labels),
) -> ClipDetails:
    return ClipDetails(interactions, files, labels)


def _fields_set(request: VideoUpdateRequest) -> set[str]:
    fields_set = getattr(request, "model_fields_set", None)
    if fields_set is not None:
        return fields_set

    return getattr(request, "__fields_set__", set())


def _map_video_error(error: Exception) -> HTTPException:
    if isinstance(error, VideoNotFoundError):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Video not found",
        )
    if isinstance(error, VideoPermissionError):
        return HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not allowed to access that video",
        )

    raise error


def _unknown_catalog_references(error: UnknownCatalogReferencesError) -> JSONResponse:
    """422 with the ids that do not exist, next to ``detail`` (B-004, B-106)."""
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={
            "detail": "Unknown categories or tags",
            "category_ids": [str(i) for i in error.category_ids],
            "tag_ids": [str(i) for i in error.tag_ids],
        },
    )


def _map_video_upload_error(error: VideoUploadError) -> HTTPException:
    if isinstance(error, VideoFileTooLargeError):
        return HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail={
                "message": "Video file is too large",
                "size_bytes": error.size_bytes,
                "limit_bytes": error.limit_bytes,
            },
        )
    if isinstance(error, VideoFileTooSmallError):
        return HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "message": "Video file is too small",
                "size_bytes": error.size_bytes,
                "limit_bytes": error.limit_bytes,
            },
        )
    if isinstance(error, VideoDurationTooShortError):
        return HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Video duration is too short",
        )
    if isinstance(error, VideoDurationTooLongError):
        return HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Video duration is too long",
        )
    if isinstance(error, VideoUnsupportedMimeTypeError):
        return HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Video type is not allowed",
        )
    if isinstance(error, VideoFileEmptyError):
        return HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Video file cannot be empty",
        )

    return HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Video upload failed",
    )


def _normalize_tag_ids(tag_ids: list[UUID]) -> list[UUID]:
    normalized_tag_ids = list(dict.fromkeys(tag_ids))
    if len(normalized_tag_ids) > read_settings(VideosSettings).max_tags_per_video:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Too many tags",
        )

    return normalized_tag_ids


_ACCESS_RULES = TypeAdapter(list[AccessRuleRequest])


def _parse_access_rules(raw: str | None) -> list[AccessRuleRequest]:
    """The ``access_rules`` form field: a JSON list of rules for the new clip (B-068)."""
    if raw is None or not raw.strip():
        return []
    try:
        rules = _ACCESS_RULES.validate_json(raw)
    except ValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=jsonable_encoder(error.errors(include_url=False, include_context=False)),
        ) from None
    keys = [(rule.subject, rule.user_id, rule.action) for rule in rules]
    if len(set(keys)) != len(keys):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="access_rules has two rules for the same subject and action",
        )
    return rules


def _normalize_required_text(value: str, field_name: str) -> str:
    text = value.strip()
    if not text:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"{field_name} cannot be blank",
        )

    return text


def _normalize_optional_text(value: str | None) -> str:
    if value is None:
        return ""

    return value.strip()


def _parse_video_filter_date(value: str | None, field_name: str):
    if value is None:
        return None

    text = value.strip()
    if not text:
        return None

    try:
        return datetime.strptime(text, VIDEO_FILTER_DATE_FORMAT).date()
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"{field_name} must use DD/MM/YYYY format",
        )


def _resolve_video_date_filters(
    *,
    created_date: str | None,
    created_from: str | None,
    created_to: str | None,
):
    exact_date = _parse_video_filter_date(created_date, "created_date")
    from_date = _parse_video_filter_date(created_from, "created_from")
    to_date = _parse_video_filter_date(created_to, "created_to")

    if exact_date is not None and (from_date is not None or to_date is not None):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="created_date cannot be combined with created_from or created_to",
        )

    if exact_date is not None:
        return exact_date, exact_date

    if from_date is not None and to_date is not None and from_date > to_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="created_from cannot be after created_to",
        )

    return from_date, to_date


def _resolve_video_sort(sort_by: str, sort_direction: str) -> tuple[str, str]:
    normalized_sort_by = sort_by.strip()
    normalized_sort_direction = sort_direction.strip().lower()
    if normalized_sort_by not in VIDEO_LIST_SORT_FIELDS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"sort_by must be one of: {', '.join(VIDEO_LIST_SORT_FIELDS)}",
        )
    if normalized_sort_direction not in VIDEO_LIST_SORT_DIRECTIONS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="sort_direction must be asc or desc",
        )

    return normalized_sort_by, normalized_sort_direction


async def _video_upload_request_hash(
    *,
    file: UploadFile,
    title: str,
    description: str,
    access_rules: list[AccessRuleRequest],
    edited: bool,
    source_created_at: datetime | None,
    category_ids: list[UUID],
    tag_ids: list[UUID],
) -> str:
    digest = hashlib.sha256()
    metadata = {
        "title": title,
        "description": description,
        "access_rules": [rule.model_dump(mode="json") for rule in access_rules],
        "edited": edited,
        "source_created_at": (
            source_created_at.isoformat() if source_created_at is not None else None
        ),
        "category_ids": sorted(str(category_id) for category_id in category_ids),
        "tag_ids": sorted(str(tag_id) for tag_id in tag_ids),
        "filename": file.filename or "video",
        "content_type": file.content_type,
    }
    digest.update(json.dumps(metadata, sort_keys=True).encode("utf-8"))

    await file.seek(0)
    while chunk := await file.read(1024 * 1024):
        digest.update(chunk)
    await file.seek(0)
    return digest.hexdigest()


def _get_or_start_idempotency_record(
    *,
    idempotency_key: str | None,
    request_hash: str,
    current_user: Actor,
    idempotency_repository: IdempotencyRepository,
):
    if idempotency_key is None:
        return None

    normalized_key = idempotency_key.strip()
    key_hash = hashlib.sha256(normalized_key.encode("utf-8")).hexdigest()[:12]
    if not normalized_key:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Idempotency-Key cannot be blank",
        )

    record = idempotency_repository.get(
        scope=VIDEO_UPLOAD_IDEMPOTENCY_SCOPE,
        user_id=str(current_user.id),
        key=normalized_key,
    )
    if record is None:
        record, created = idempotency_repository.start(
            scope=VIDEO_UPLOAD_IDEMPOTENCY_SCOPE,
            user_id=str(current_user.id),
            key=normalized_key,
            request_hash=request_hash,
        )
        if created:
            logger.info(
                "Idempotency record started scope=%s owner_id=%s key_hash=%s",
                VIDEO_UPLOAD_IDEMPOTENCY_SCOPE,
                current_user.id,
                key_hash,
            )
            return record

    if record.request_hash != request_hash:
        logger.warning(
            "Idempotency conflict scope=%s owner_id=%s key_hash=%s",
            VIDEO_UPLOAD_IDEMPOTENCY_SCOPE,
            current_user.id,
            key_hash,
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Idempotency-Key was already used with a different request",
        )
    if record.status == "completed" and record.response_body is not None:
        logger.info(
            "Idempotency replay scope=%s owner_id=%s key_hash=%s status_code=%s",
            VIDEO_UPLOAD_IDEMPOTENCY_SCOPE,
            current_user.id,
            key_hash,
            record.response_status_code or status.HTTP_201_CREATED,
        )
        return JSONResponse(
            status_code=record.response_status_code or status.HTTP_201_CREATED,
            content=record.response_body,
        )
    if record.status == "processing":
        if idempotency_repository.take_over(record, idle_for=ABANDONED_UPLOAD_AFTER):
            logger.warning(
                "Idempotency key of an abandoned upload taken over scope=%s owner_id=%s key_hash=%s",
                VIDEO_UPLOAD_IDEMPOTENCY_SCOPE,
                current_user.id,
                key_hash,
            )
            return record
        logger.warning(
            "Idempotency request still processing scope=%s owner_id=%s key_hash=%s",
            VIDEO_UPLOAD_IDEMPOTENCY_SCOPE,
            current_user.id,
            key_hash,
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Idempotent request is still processing",
        )

    return record


@router.post("/videos", response_model=VideoDetailResponse, status_code=status.HTTP_201_CREATED)
async def upload_video(
    file: UploadFile = File(...),
    title: str = Form(..., min_length=1, max_length=255),
    description: str | None = Form(default=None, max_length=5000),
    access_rules: str | None = Form(default=None),
    edited: bool = Form(default=False),
    source_created_at: datetime | None = Form(default=None),
    category_ids: list[UUID] = Form(default=[]),
    tag_ids: list[UUID] = Form(default=[]),
    current_user: Actor = Depends(get_current_actor),
    upload_video_use_case: UploadVideo = Depends(get_upload_video),
    idempotency_repository: IdempotencyRepository = Depends(get_idempotency_repository),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    labels: ReadClipLabels = Depends(get_clip_labels),
    get_video_use_case: GetVideo = Depends(get_get_video),
) -> VideoDetailResponse | JSONResponse:
    original_filename = file.filename or "video"
    upload_size = getattr(file, "size", None)
    normalized_title = _normalize_required_text(title, "title")
    normalized_description = _normalize_optional_text(description)
    normalized_tag_ids = _normalize_tag_ids(tag_ids)
    parsed_access_rules = _parse_access_rules(access_rules)

    request_hash = await _video_upload_request_hash(
        file=file,
        title=normalized_title,
        description=normalized_description,
        access_rules=parsed_access_rules,
        edited=edited,
        source_created_at=source_created_at,
        category_ids=category_ids,
        tag_ids=normalized_tag_ids,
    )
    idempotency_record_or_response = _get_or_start_idempotency_record(
        idempotency_key=idempotency_key,
        request_hash=request_hash,
        current_user=current_user,
        idempotency_repository=idempotency_repository,
    )
    if isinstance(idempotency_record_or_response, JSONResponse):
        await file.close()
        return idempotency_record_or_response
    idempotency_record = idempotency_record_or_response

    if idempotency_record is not None and idempotency_record.status == "saved":
        # The first request saved the clip and failed before answering: answer with that clip.
        await file.close()
        try:
            video = get_video_use_case.execute(UUID(idempotency_record.response_body["id"]), current_user)
        except (VideoNotFoundError, VideoPermissionError) as error:
            raise _map_video_error(error)
        return _finish_upload(video, current_user, labels, idempotency_repository, idempotency_record)

    try:
        await file.seek(0)
        video = upload_video_use_case.execute(
            UploadVideoCommand(
                owner_id=current_user.id,
                title=normalized_title,
                description=normalized_description,
                original_filename=original_filename,
                content_type=file.content_type,
                file=file.file,
                edited=edited,
                source_created_at=source_created_at,
                category_ids=category_ids,
                tag_ids=normalized_tag_ids,
                access_rules=[rule.to_spec() for rule in parsed_access_rules],
            ),
            current_user,
        )
        logger.info(
            "Video uploaded video_id=%s owner_id=%s filename=%s content_type=%s "
            "size_bytes=%s idempotent=%s",
            video.id,
            current_user.id,
            original_filename,
            file.content_type or "-",
            upload_size if upload_size is not None else "-",
            idempotency_record is not None,
        )
    except HTTPException as error:
        if idempotency_record is not None and error.status_code >= 500:
            idempotency_repository.fail(idempotency_record, str(error.detail))
        raise
    except VideoUploadError as error:
        logger.warning(
            "Video upload rejected owner_id=%s filename=%s content_type=%s "
            "size_bytes=%s error_type=%s",
            current_user.id,
            original_filename,
            file.content_type or "-",
            upload_size if upload_size is not None else "-",
            type(error).__name__,
        )
        if idempotency_record is not None:
            idempotency_repository.delete(idempotency_record)
        raise _map_video_upload_error(error)
    except UnknownCatalogReferencesError as error:
        # Checked before the file is stored: nothing was saved.
        if idempotency_record is not None:
            idempotency_repository.delete(idempotency_record)
        return _unknown_catalog_references(error)
    except (UnknownUserError, DuplicateRuleError) as error:
        # A rule of access_rules is rejected: nothing was saved (B-068).
        if idempotency_record is not None:
            idempotency_repository.delete(idempotency_record)
        detail = "access_rules names a user that does not exist" if isinstance(error, UnknownUserError) else (
            "access_rules has two rules for the same subject and action"
        )
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail) from None
    except Exception as error:
        logger.exception(
            "Video upload failed owner_id=%s filename=%s content_type=%s "
            "size_bytes=%s error_type=%s",
            current_user.id,
            original_filename,
            file.content_type or "-",
            upload_size if upload_size is not None else "-",
            type(error).__name__,
        )
        if idempotency_record is not None:
            idempotency_repository.fail(idempotency_record, str(error))
        raise
    finally:
        await file.close()

    if idempotency_record is not None:
        idempotency_repository.mark_saved(idempotency_record, str(video.id))
    return _finish_upload(video, current_user, labels, idempotency_repository, idempotency_record)


def _finish_upload(
    video: Video,
    current_user: Actor,
    labels: ReadClipLabels,
    idempotency_repository: IdempotencyRepository,
    idempotency_record,
) -> VideoDetailResponse:
    """Build the answer of an upload and keep it under its key, if it has one."""
    response = VideoDetailResponse.from_domain(
        video,
        labels.read([video]),
        current_user=current_user,
        is_favorite=False,
        reaction_counts={},
        seen_at_by_video={},  # just uploaded: not seen yet
    )
    if idempotency_record is not None:
        idempotency_repository.complete(
            idempotency_record,
            response_status_code=status.HTTP_201_CREATED,
            response_body=jsonable_encoder(response),
        )
        logger.info(
            "Idempotency record completed scope=%s owner_id=%s video_id=%s",
            VIDEO_UPLOAD_IDEMPOTENCY_SCOPE,
            current_user.id,
            video.id,
        )
    return response


@router.get("/videos", response_model=VideoListResponse)
def list_videos(
    title: str | None = Query(default=None),
    category_ids: list[UUID] | None = Query(default=None),
    tag_ids: list[UUID] | None = Query(default=None),
    owner_id: UUID | None = Query(default=None),
    created_date: str | None = Query(default=None, min_length=10, max_length=10),
    created_from: str | None = Query(default=None, min_length=10, max_length=10),
    created_to: str | None = Query(default=None, min_length=10, max_length=10),
    edited: bool | None = Query(default=None),
    seen: bool | None = Query(default=None),
    sort_by: str = Query(default=VIDEO_LIST_DEFAULT_SORT_BY),
    sort_direction: str = Query(default=VIDEO_LIST_DEFAULT_SORT_DIRECTION),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: Actor | None = Depends(get_optional_current_actor),
    list_videos_use_case: ListVideos = Depends(get_list_videos),
    details: ClipDetails = Depends(get_clip_details),
) -> VideoListResponse:
    if seen is not None and current_user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="seen needs a session")
    resolved_created_from, resolved_created_to = _resolve_video_date_filters(
        created_date=created_date,
        created_from=created_from,
        created_to=created_to,
    )
    resolved_sort_by, resolved_sort_direction = _resolve_video_sort(
        sort_by,
        sort_direction,
    )
    result = list_videos_use_case.execute(
        ListVideosQuery(
            title=title,
            category_ids=category_ids,
            tag_ids=tag_ids,
            owner_id=owner_id,
            created_from=resolved_created_from,
            created_to=resolved_created_to,
            edited=edited,
            seen=seen,
            sort_by=resolved_sort_by,
            sort_direction=resolved_sort_direction,
            limit=limit,
            offset=offset,
        ),
        current_user,
    )

    return VideoListResponse(
        items=details.of(result.items, current_user), total=result.total, limit=limit, offset=offset
    )


@favorites_router.get("/me/video-favorites", response_model=VideoListResponse)
def list_my_video_favorites(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: Actor = Depends(get_current_actor),
    list_favorites: ListFavorites = Depends(get_list_favorites),
    details: ClipDetails = Depends(get_clip_details),
) -> VideoListResponse:
    result = list_favorites.execute(current_user, limit=limit, offset=offset)
    return VideoListResponse(
        items=details.of(result.items, current_user), total=result.total, limit=limit, offset=offset
    )


@router.get("/carousel", response_model=CarouselResponse)
def get_carousel(
    current_user: Actor | None = Depends(get_optional_current_actor),
    carousel: DailyCarousel = Depends(get_daily_carousel),
    get_video_use_case: GetVideo = Depends(get_get_video),
    details: ClipDetails = Depends(get_clip_details),
) -> CarouselResponse:
    """Today's carousel (B-078, decision 37), without a session; each clip as in ``/videos``."""
    today = carousel.read()
    videos = []
    for video_id in today.clip_ids:
        try:
            videos.append(get_video_use_case.execute(video_id, current_user))
        except (VideoNotFoundError, VideoPermissionError):
            continue  # public a moment ago; a rule naming this user, or a deletion since
    return CarouselResponse(date=today.day, items=details.of(videos, current_user))


@router.get("/videos/{video_id}", response_model=VideoDetailResponse)
def get_video(
    video_id: UUID,
    current_user: Actor | None = Depends(get_optional_current_actor),
    get_video_use_case: GetVideo = Depends(get_get_video),
    details: ClipDetails = Depends(get_clip_details),
) -> VideoDetailResponse:
    try:
        video = get_video_use_case.execute(video_id, current_user)
    except (VideoNotFoundError, VideoPermissionError) as error:
        raise _map_video_error(error)

    return details.of([video], current_user)[0]


@router.patch("/videos/{video_id}", response_model=VideoDetailResponse)
def update_video(
    video_id: UUID,
    request: VideoUpdateRequest,
    current_user: Actor = Depends(get_current_actor),
    update_video_use_case: UpdateVideo = Depends(get_update_video),
    details: ClipDetails = Depends(get_clip_details),
) -> VideoDetailResponse | JSONResponse:
    fields_set = _fields_set(request)

    try:
        video = update_video_use_case.execute(
            UpdateVideoCommand(
                video_id=video_id,
                title=request.title if "title" in fields_set else None,
                description=(
                    request.description if "description" in fields_set else None
                ),
                edited=request.edited if "edited" in fields_set else None,
                category_ids=(
                    request.category_ids if "category_ids" in fields_set else None
                ),
                tag_ids=request.tag_ids if "tag_ids" in fields_set else None,
                source_created_at=(
                    request.source_created_at
                    if "source_created_at" in fields_set
                    else None
                ),
                source_created_at_set="source_created_at" in fields_set,
            ),
            current_user,
        )
    except UnknownCatalogReferencesError as error:
        return _unknown_catalog_references(error)
    except (VideoNotFoundError, VideoPermissionError) as error:
        raise _map_video_error(error)

    return details.of([video], current_user)[0]


_RETRY_ERROR_STATUS = {
    RetryVideoNotFoundError: status.HTTP_404_NOT_FOUND,
    VideoAlreadyProcessedError: status.HTTP_409_CONFLICT,
    VideoNotFailedError: status.HTTP_409_CONFLICT,
}


@router.post("/videos/{video_id}/processing/retry", response_model=VideoDetailResponse)
def retry_video_processing(
    video_id: UUID,
    current_user: Actor = Depends(require_super_admin_actor),
    retry_processing: RetryVideoProcessing = Depends(get_retry_video_processing),
    get_video_use_case: GetVideo = Depends(get_get_video),
    files: FilesOfClips = Depends(get_files_of_clips),
    labels: ReadClipLabels = Depends(get_clip_labels),
) -> VideoDetailResponse:
    try:
        retry_processing.execute(video_id, current_user)
        video = get_video_use_case.execute(video_id, current_user)
    except RetryProcessingError as error:
        raise HTTPException(status_code=_RETRY_ERROR_STATUS[type(error)], detail=str(error)) from None
    except (VideoNotFoundError, VideoPermissionError) as error:
        raise _map_video_error(error)

    return VideoDetailResponse.from_domain(
        video,
        labels.read([video]),
        current_user=current_user,
        is_favorite=False,
        reaction_counts={},
        files=files.read([video_id]).get(video_id, ClipFiles()),
    )


@router.delete("/videos/{video_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_video(
    video_id: UUID,
    current_user: Actor = Depends(get_current_actor),
    delete_video_use_case: DeleteVideo = Depends(get_delete_video),
) -> Response:
    try:
        delete_video_use_case.execute(video_id, current_user)
    except (VideoNotFoundError, VideoPermissionError) as error:
        raise _map_video_error(error)

    return Response(status_code=status.HTTP_204_NO_CONTENT)




_RULE_ERRORS = {
    VideoNotFoundError: (status.HTTP_404_NOT_FOUND, "Video not found"),
    AccessPermissionError: (status.HTTP_403_FORBIDDEN, "Not allowed to manage the rules of that video"),
    RuleNotFoundError: (status.HTTP_404_NOT_FOUND, "Access rule not found"),
    DuplicateRuleError: (status.HTTP_409_CONFLICT, "That subject already has a rule for that action"),
    UnknownUserError: (status.HTTP_422_UNPROCESSABLE_CONTENT, "user_id is not a user of this instance"),
}


def _rule_error(error: Exception) -> HTTPException:
    code, detail = _RULE_ERRORS[type(error)]
    return HTTPException(status_code=code, detail=detail)


@router.get("/videos/{video_id}/access-rules", response_model=list[AccessRuleResponse])
def list_video_access_rules(
    video_id: UUID,
    current_user: Actor = Depends(get_current_actor),
    clip_rules: ClipAccessRules = Depends(get_clip_access_rules),
) -> list[AccessRuleResponse]:
    try:
        rules = clip_rules.list(video_id, current_user)
    except tuple(_RULE_ERRORS) as error:
        raise _rule_error(error) from None
    return [AccessRuleResponse.from_domain(rule) for rule in rules]


@router.post("/videos/{video_id}/access-rules", response_model=AccessRuleResponse, status_code=status.HTTP_201_CREATED)
def add_video_access_rule(
    video_id: UUID,
    request: AccessRuleRequest,
    current_user: Actor = Depends(get_current_actor),
    clip_rules: ClipAccessRules = Depends(get_clip_access_rules),
) -> AccessRuleResponse:
    try:
        rule = clip_rules.add(video_id, request.to_spec(), current_user)
    except tuple(_RULE_ERRORS) as error:
        raise _rule_error(error) from None
    return AccessRuleResponse.from_domain(rule)


@router.delete("/videos/{video_id}/access-rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_video_access_rule(
    video_id: UUID,
    rule_id: UUID,
    current_user: Actor = Depends(get_current_actor),
    clip_rules: ClipAccessRules = Depends(get_clip_access_rules),
) -> Response:
    try:
        clip_rules.remove(video_id, rule_id, current_user)
    except tuple(_RULE_ERRORS) as error:
        raise _rule_error(error) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)


LINK_UNAVAILABLE = "Link not found"  # one answer for every failure (decision 28b)


def link_unavailable() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=LINK_UNAVAILABLE)


@router.get("/links/{code}", response_model=LinkedVideoResponse)
def open_link(
    current_user: Actor | None = Depends(get_optional_current_actor),
    linked_video: GetLinkedVideo = Depends(get_linked_video),
    grant: LinkGrant = Depends(get_grant_of_link),
    open_links: OpenLinks = Depends(get_link_opener),
    details: ClipDetails = Depends(get_clip_details),
) -> LinkedVideoResponse:
    """The clip of a link. Each successful opening counts as one use."""
    try:
        video = linked_video.execute(current_user, Action.VIEW)
    except LinkUnavailableError:
        raise link_unavailable() from None
    open_links.record_use(grant)
    detail = details.of([video], current_user)[0]
    return LinkedVideoResponse(
        **detail.model_dump(),
        link_actions=sorted(grant.link.actions, key=list(Action).index),
        link_expires_at=grant.link.expires_at,
    )
