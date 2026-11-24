from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.shared.wiring import get_current_actor, get_unit_of_work, require_admin_actor
from app.shared.domain.actor import Actor
from app.modules.catalog.domain.ports import VideoTagRepository
from app.modules.catalog.domain.catalog import VideoTagCreate
from app.modules.catalog.entrypoints.schemas import VideoTagCreateRequest, VideoTagResponse
from app.modules.catalog.wiring import get_video_tag_repository
from app.shared.infrastructure.logging import get_logger
from app.shared.domain.unit_of_work import UnitOfWork


router = APIRouter(prefix="/tags", tags=["tags"])
logger = get_logger(__name__)


@router.get("", response_model=list[VideoTagResponse])
def list_video_tags(
    id: str | None = Query(default=None, min_length=1, max_length=36),
    name: str | None = Query(default=None, min_length=1, max_length=100),
    repository: VideoTagRepository = Depends(get_video_tag_repository),
) -> list[VideoTagResponse]:
    id_filter = id.strip() if id is not None else None
    name_filter = name.strip() if name is not None else None
    if id_filter == "":
        id_filter = None
    if name_filter == "":
        name_filter = None

    tags = (
        repository.search(id=id_filter, name=name_filter)
        if id_filter is not None or name_filter is not None
        else repository.list()
    )
    return [VideoTagResponse.from_domain(tag) for tag in tags]


@router.get("/{tag_id}", response_model=VideoTagResponse)
def get_video_tag(
    tag_id: UUID,
    repository: VideoTagRepository = Depends(get_video_tag_repository),
) -> VideoTagResponse:
    tag = repository.get_by_id(tag_id)
    if tag is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Video tag not found",
        )

    return VideoTagResponse.from_domain(tag)


@router.post("", response_model=VideoTagResponse, status_code=status.HTTP_201_CREATED)
def create_video_tag(
    request: VideoTagCreateRequest,
    current_user: Actor = Depends(get_current_actor),
    repository: VideoTagRepository = Depends(get_video_tag_repository),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
) -> VideoTagResponse:
    tag = repository.create(VideoTagCreate(name=request.name))
    unit_of_work.commit()
    logger.info("Video tag created tag_id=%s requested_by=%s", tag.id, current_user.id)
    return VideoTagResponse.from_domain(tag)


@router.patch("/{tag_id}", response_model=VideoTagResponse)
def update_video_tag(
    tag_id: UUID,
    request: VideoTagCreateRequest,
    current_user: Actor = Depends(get_current_actor),
    repository: VideoTagRepository = Depends(get_video_tag_repository),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
) -> VideoTagResponse:
    tag = repository.update(tag_id, VideoTagCreate(name=request.name))
    unit_of_work.commit()
    if tag is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Video tag not found",
        )

    logger.info("Video tag updated tag_id=%s requested_by=%s", tag.id, current_user.id)
    return VideoTagResponse.from_domain(tag)


@router.delete("/{tag_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_video_tag(
    tag_id: UUID,
    current_user: Actor = Depends(require_admin_actor),
    repository: VideoTagRepository = Depends(get_video_tag_repository),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
) -> Response:
    deleted = repository.delete(tag_id)
    unit_of_work.commit()
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Video tag not found",
        )

    logger.info("Video tag deleted tag_id=%s requested_by=%s", tag_id, current_user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
