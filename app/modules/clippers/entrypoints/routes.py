"""Clipper profiles over HTTP (B-073): a public listing, a profile, its avatar, and the user's own star clip."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.modules.clippers.application.profiles import (
    ClipperNotFoundError,
    ClipperQueries,
    StarClip,
    StarClipNotAllowedError,
    StarClipNotFoundError,
)
from app.modules.clippers.entrypoints.schemas import ClipperListResponse, ClipperResponse, StarClipRequest
from app.modules.clippers.wiring import get_clipper_queries, get_star_clip
from app.shared.domain.actor import Actor
from app.shared.wiring import get_current_actor

router = APIRouter(tags=["clippers"])

_NOT_FOUND = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clipper not found")


@router.get("/clippers", response_model=ClipperListResponse)
def list_clippers(
    q: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    queries: ClipperQueries = Depends(get_clipper_queries),
) -> ClipperListResponse:
    return ClipperListResponse.from_page(queries.list(q, limit, offset), limit, offset)


@router.get("/clippers/{user_id}", response_model=ClipperResponse)
def get_clipper(user_id: UUID, queries: ClipperQueries = Depends(get_clipper_queries)) -> ClipperResponse:
    try:
        return ClipperResponse.from_view(queries.get(user_id))
    except ClipperNotFoundError:
        raise _NOT_FOUND from None


@router.get("/clippers/{user_id}/avatar")
def get_clipper_avatar(user_id: UUID, queries: ClipperQueries = Depends(get_clipper_queries)) -> Response:
    try:
        image, media_type = queries.avatar(user_id)
    except ClipperNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Avatar not found") from None
    return Response(content=image, media_type=media_type, headers={"X-Content-Type-Options": "nosniff"})


@router.put("/me/clipper/star-clip", status_code=status.HTTP_204_NO_CONTENT)
def choose_star_clip(
    request: StarClipRequest,
    actor: Actor = Depends(get_current_actor),
    star_clip: StarClip = Depends(get_star_clip),
) -> Response:
    try:
        star_clip.choose(actor, request.video_id)
    except StarClipNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video not found") from None
    except StarClipNotAllowedError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The star clip must be one of your own ready clips that anyone can see",
        ) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/me/clipper/star-clip", status_code=status.HTTP_204_NO_CONTENT)
def clear_star_clip(actor: Actor = Depends(get_current_actor), star_clip: StarClip = Depends(get_star_clip)) -> Response:
    try:
        star_clip.clear(actor)
    except StarClipNotFoundError:
        raise _NOT_FOUND from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)
