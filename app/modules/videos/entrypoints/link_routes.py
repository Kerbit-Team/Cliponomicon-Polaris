"""Routes to manage the temporary links of a clip (B-069, decision 28).

Opening one (``GET /links/{code}``) is in ``routes.py``, which may use ``interactions``
for the reactions of the detail; its files are in ``media`` and its reactions and
favorite in ``interactions``.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.modules.access.public import (
    AccessPermissionError,
    InvalidLinkError,
    LinkDurationError,
    LinkNotFoundError,
    ManageLinks,
)
from app.modules.videos.application.clip_links import ClipLinks
from app.modules.videos.application.errors import VideoNotFoundError
from app.modules.videos.entrypoints.schemas import (
    TemporaryLinkListResponse,
    TemporaryLinkRequest,
    TemporaryLinkResponse,
)
from app.modules.videos.wiring import get_clip_links, get_my_links
from app.shared.domain.actor import Actor
from app.shared.infrastructure.db.types import utc_now
from app.shared.wiring import get_current_actor

router = APIRouter(tags=["temporary links"])

_LINK_ERRORS = {
    VideoNotFoundError: (status.HTTP_404_NOT_FOUND, "Video not found"),
    AccessPermissionError: (status.HTTP_403_FORBIDDEN, "Not allowed to manage the links of that video"),
    LinkNotFoundError: (status.HTTP_404_NOT_FOUND, "Temporary link not found"),
    InvalidLinkError: (status.HTTP_422_UNPROCESSABLE_CONTENT, "actions must include view"),
}


def _link_error(error: Exception) -> HTTPException:
    if isinstance(error, LinkDurationError):
        return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))
    code, detail = _LINK_ERRORS[type(error)]
    return HTTPException(status_code=code, detail=detail)


_ERRORS = (*_LINK_ERRORS, LinkDurationError)


@router.post("/videos/{video_id}/links", response_model=TemporaryLinkResponse, status_code=status.HTTP_201_CREATED)
def create_video_link(
    video_id: UUID,
    request: TemporaryLinkRequest,
    current_user: Actor = Depends(get_current_actor),
    clip_links: ClipLinks = Depends(get_clip_links),
) -> TemporaryLinkResponse:
    try:
        link = clip_links.create(video_id, request.to_new_link(), current_user)
    except _ERRORS as error:
        raise _link_error(error) from None
    return TemporaryLinkResponse.from_domain(link, utc_now())


@router.get("/videos/{video_id}/links", response_model=list[TemporaryLinkResponse])
def list_video_links(
    video_id: UUID,
    current_user: Actor = Depends(get_current_actor),
    clip_links: ClipLinks = Depends(get_clip_links),
) -> list[TemporaryLinkResponse]:
    try:
        links = clip_links.list(video_id, current_user)
    except _ERRORS as error:
        raise _link_error(error) from None
    now = utc_now()
    return [TemporaryLinkResponse.from_domain(link, now) for link in links]


@router.delete("/videos/{video_id}/links/{link_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_video_link(
    video_id: UUID,
    link_id: UUID,
    current_user: Actor = Depends(get_current_actor),
    clip_links: ClipLinks = Depends(get_clip_links),
) -> Response:
    try:
        clip_links.revoke(video_id, link_id, current_user)
    except _ERRORS as error:
        raise _link_error(error) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me/links", response_model=TemporaryLinkListResponse)
def list_my_links(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: Actor = Depends(get_current_actor),
    manage_links: ManageLinks = Depends(get_my_links),
) -> TemporaryLinkListResponse:
    links, total = manage_links.mine(current_user, limit, offset)
    now = utc_now()
    return TemporaryLinkListResponse(
        items=[TemporaryLinkResponse.from_domain(link, now) for link in links], total=total, limit=limit, offset=offset
    )

