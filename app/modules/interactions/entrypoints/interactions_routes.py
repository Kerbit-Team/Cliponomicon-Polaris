from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.shared.wiring import get_current_actor, get_optional_current_actor
from app.shared.domain.actor import Actor
from app.modules.interactions.domain.ports import InteractionRepository, ViewRepository
from app.modules.videos.application.errors import VideoNotFoundError, VideoPermissionError
from app.modules.interactions.application.errors import VideoReactionLimitError
from app.modules.interactions.application.favorite_video import FavoriteVideo
from app.modules.interactions.application.react_to_video import ReactToVideo
from app.modules.interactions.application.views import TrackViews
from app.modules.interactions.application.comments import Comments, CommentNotFoundError, CommentPermissionError
from app.modules.interactions.domain.comments import CommentLengthError
from app.modules.interactions.application.errors import ClipNotFoundError, ClipNotVisibleError
from app.modules.interactions.domain.views import ViewOrigin
from app.modules.videos.entrypoints.schemas import VideoListResponse
from app.modules.interactions.entrypoints.schemas import (
    CommentListResponse,
    CommentRequest,
    CommentResponse,
    LinkViewRequest,
    MarkSeenRequest,
    MarkSeenResponse,
    VideoViewRequest,
    VideoReactionCountResponse,
    VideoReactionRequest,
    VideoReactionResponse,
)
from app.modules.access.public import LinkGrant
from app.modules.interactions.wiring import (
    get_comments,
    get_comments_by_link,
    get_favorite_video,
    get_favorite_video_by_link,
    get_grant_of_link,
    get_react_to_video_by_link,
    get_track_views,
    get_track_views_by_link,
    get_view_repository,
    get_interaction_repository,
    get_react_to_video,
)


router = APIRouter(prefix="/interactions", tags=["interactions"])
# Routes outside the /interactions prefix: those of a temporary link (B-069) and the views of decision 33 (B-070).
unprefixed_router = APIRouter(tags=["temporary links"])


def _map_video_error(error: Exception) -> HTTPException:
    if isinstance(error, VideoNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video not found")
    if isinstance(error, VideoPermissionError):
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not allowed to access that video")
    if isinstance(error, VideoReactionLimitError):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        )
    raise error


@router.post("/videos/{video_id}/favorite", status_code=status.HTTP_204_NO_CONTENT)
def favorite_video(video_id: UUID, current_user: Actor = Depends(get_current_actor), favorite_video_use_case: FavoriteVideo = Depends(get_favorite_video)) -> Response:
    try:
        favorite_video_use_case.add(video_id, current_user)
    except (VideoNotFoundError, VideoPermissionError) as error:
        raise _map_video_error(error)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/videos/{video_id}/favorite", status_code=status.HTTP_204_NO_CONTENT)
def unfavorite_video(video_id: UUID, current_user: Actor = Depends(get_current_actor), favorite_video_use_case: FavoriteVideo = Depends(get_favorite_video)) -> Response:
    try:
        favorite_video_use_case.remove(video_id, current_user)
    except (VideoNotFoundError, VideoPermissionError) as error:
        raise _map_video_error(error)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me/video-favorites", response_model=VideoListResponse)
def list_my_video_favorites(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: Actor = Depends(get_current_actor),
    favorite_video_use_case: FavoriteVideo = Depends(get_favorite_video),
    react_to_video: ReactToVideo = Depends(get_react_to_video),
    interaction_repository: InteractionRepository = Depends(get_interaction_repository),
    views: ViewRepository = Depends(get_view_repository),
) -> VideoListResponse:
    result = favorite_video_use_case.list_user_favorites(current_user, limit=limit, offset=offset)
    favorites_by_video_id = {
        video.id: interaction_repository.is_favorite(video.id, current_user.id)
        for video in result.items
    }
    reaction_counts_by_video_id = {
        video.id: react_to_video.get_counts(video.id, current_user)
        for video in result.items
    }
    return VideoListResponse.from_result(
        result,
        limit=limit,
        offset=offset,
        current_user=current_user,
        favorites_by_video_id=favorites_by_video_id,
        reaction_counts_by_video_id=reaction_counts_by_video_id,
        seen_at_by_video=views.seen_at_by_video(current_user.id, [video.id for video in result.items]),
    )


@router.get("/videos/{video_id}/reactions", response_model=list[VideoReactionCountResponse])
def get_video_reactions(video_id: UUID, current_user: Actor | None = Depends(get_optional_current_actor), react_to_video: ReactToVideo = Depends(get_react_to_video)) -> list[VideoReactionCountResponse]:
    try:
        reaction_counts = react_to_video.get_counts(video_id, current_user)
    except (VideoNotFoundError, VideoPermissionError) as error:
        raise _map_video_error(error)
    return [VideoReactionCountResponse(type=reaction_type, count=count) for reaction_type, count in sorted(reaction_counts.items())]


@router.post("/videos/{video_id}/reactions", response_model=VideoReactionResponse)
def react_to_video_route(video_id: UUID, request: VideoReactionRequest, current_user: Actor = Depends(get_current_actor), react_to_video: ReactToVideo = Depends(get_react_to_video)) -> VideoReactionResponse:
    try:
        reaction = react_to_video.set(video_id, request.reaction_type, current_user)
    except (VideoNotFoundError, VideoPermissionError, VideoReactionLimitError) as error:
        raise _map_video_error(error)
    return VideoReactionResponse.from_domain(reaction)


@router.delete("/videos/{video_id}/reactions", status_code=status.HTTP_204_NO_CONTENT)
def delete_video_reaction(video_id: UUID, current_user: Actor = Depends(get_current_actor), react_to_video: ReactToVideo = Depends(get_react_to_video)) -> Response:
    try:
        react_to_video.remove(video_id, current_user)
    except (VideoNotFoundError, VideoPermissionError) as error:
        raise _map_video_error(error)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _linked_clip(grant: LinkGrant):
    if grant.clip_id is None:
        raise _link_unavailable()
    return grant.clip_id


def _link_unavailable() -> HTTPException:
    # One answer for every failure of the link (decision 28b), also «interact» not given.
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Link not found")


def _link_errors(call):
    try:
        return call()
    except (VideoNotFoundError, VideoPermissionError):
        raise _link_unavailable() from None
    except VideoReactionLimitError as error:
        raise _map_video_error(error)


@unprefixed_router.post("/links/{code}/favorite", status_code=status.HTTP_204_NO_CONTENT)
def favorite_linked_video(
    current_user: Actor = Depends(get_current_actor),
    grant: LinkGrant = Depends(get_grant_of_link),
    favorite_video_use_case: FavoriteVideo = Depends(get_favorite_video_by_link),
) -> Response:
    _link_errors(lambda: favorite_video_use_case.add(_linked_clip(grant), current_user))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@unprefixed_router.delete("/links/{code}/favorite", status_code=status.HTTP_204_NO_CONTENT)
def unfavorite_linked_video(
    current_user: Actor = Depends(get_current_actor),
    grant: LinkGrant = Depends(get_grant_of_link),
    favorite_video_use_case: FavoriteVideo = Depends(get_favorite_video_by_link),
) -> Response:
    _link_errors(lambda: favorite_video_use_case.remove(_linked_clip(grant), current_user))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@unprefixed_router.post("/links/{code}/reactions", response_model=VideoReactionResponse)
def react_to_linked_video(
    request: VideoReactionRequest,
    current_user: Actor = Depends(get_current_actor),
    grant: LinkGrant = Depends(get_grant_of_link),
    react_to_video: ReactToVideo = Depends(get_react_to_video_by_link),
) -> VideoReactionResponse:
    reaction = _link_errors(lambda: react_to_video.set(_linked_clip(grant), request.reaction_type, current_user))
    return VideoReactionResponse.from_domain(reaction)


@unprefixed_router.delete("/links/{code}/reactions", status_code=status.HTTP_204_NO_CONTENT)
def delete_linked_video_reaction(
    current_user: Actor = Depends(get_current_actor),
    grant: LinkGrant = Depends(get_grant_of_link),
    react_to_video: ReactToVideo = Depends(get_react_to_video_by_link),
) -> Response:
    _link_errors(lambda: react_to_video.remove(_linked_clip(grant), current_user))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# Seen and not seen (B-070, decision 33). The paths are those of the decision, outside /interactions.


def _clip_error(error: Exception, through_link: bool) -> HTTPException:
    """404 or 403 for the clip; through a link, the one 404 of a link that does not work (decision 28b)."""
    if through_link:
        return _link_unavailable()
    if isinstance(error, ClipNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, "Video not found")
    return HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed to access that video")


def _view_errors(call, *, through_link: bool = False):
    try:
        return call()
    except (ClipNotFoundError, ClipNotVisibleError) as error:
        raise _clip_error(error, through_link) from None


@unprefixed_router.post("/videos/{video_id}/views", status_code=status.HTTP_204_NO_CONTENT)
def record_video_view(
    video_id: UUID,
    request: VideoViewRequest,
    current_user: Actor | None = Depends(get_optional_current_actor),
    track_views: TrackViews = Depends(get_track_views),
) -> Response:
    """Playback started. Anonymous visitors get 204 and nothing is recorded."""
    _view_errors(lambda: track_views.record(video_id, current_user, request.origin, request.device))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@unprefixed_router.put("/videos/{video_id}/seen", status_code=status.HTTP_204_NO_CONTENT)
def mark_video_seen(
    video_id: UUID,
    current_user: Actor = Depends(get_current_actor),
    track_views: TrackViews = Depends(get_track_views),
) -> Response:
    _view_errors(lambda: track_views.mark(video_id, current_user))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@unprefixed_router.delete("/videos/{video_id}/seen", status_code=status.HTTP_204_NO_CONTENT)
def unmark_video_seen(
    video_id: UUID,
    current_user: Actor = Depends(get_current_actor),
    track_views: TrackViews = Depends(get_track_views),
) -> Response:
    _view_errors(lambda: track_views.unmark(video_id, current_user))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@unprefixed_router.post("/videos/seen", response_model=MarkSeenResponse)
def mark_videos_seen(
    request: MarkSeenRequest,
    current_user: Actor = Depends(get_current_actor),
    track_views: TrackViews = Depends(get_track_views),
) -> MarkSeenResponse:
    result = track_views.mark_many(current_user, None if request.all else request.video_ids)
    return MarkSeenResponse(marked=result.marked, skipped=result.skipped)


@unprefixed_router.post("/links/{code}/views", status_code=status.HTTP_204_NO_CONTENT)
def record_linked_video_view(
    request: LinkViewRequest,
    current_user: Actor | None = Depends(get_optional_current_actor),
    grant: LinkGrant = Depends(get_grant_of_link),
    track_views: TrackViews = Depends(get_track_views_by_link),
) -> Response:
    """Playback through a link, with origin ``link``. Every failure of the link is the same 404."""
    _view_errors(
        lambda: track_views.record(_linked_clip(grant), current_user, ViewOrigin.LINK, request.device), through_link=True
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# Comments (B-071, decision 34).


def _comment_errors(call, *, through_link: bool = False):
    try:
        return call()
    except CommentLengthError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    except CommentNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Comment not found") from None
    except CommentPermissionError:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed to change that comment") from None
    except (ClipNotFoundError, ClipNotVisibleError) as error:
        raise _clip_error(error, through_link) from None


def _own_comment(comments: Comments, comment, actor: Actor) -> CommentResponse:
    # The author of a comment just written or edited may always edit and delete it.
    return CommentResponse.from_domain(
        comment, usernames={actor.id: comments.username(actor.id)}, actor=actor, clip_owner_id=None
    )


def _comment_list(comments: Comments, video_id, actor, limit, offset, through_link=False) -> CommentListResponse:
    result = _comment_errors(lambda: comments.list(video_id, actor, limit, offset), through_link=through_link)
    return CommentListResponse(
        items=[
            CommentResponse.from_domain(comment, usernames=result.authors, actor=actor, clip_owner_id=result.clip_owner_id)
            for comment in result.page.items
        ],
        total=result.page.total,
        limit=limit,
        offset=offset,
    )


@unprefixed_router.get("/videos/{video_id}/comments", response_model=CommentListResponse)
def list_video_comments(
    video_id: UUID,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: Actor | None = Depends(get_optional_current_actor),
    comments: Comments = Depends(get_comments),
) -> CommentListResponse:
    """Oldest first, like a conversation; deleted ones keep their place without text."""
    return _comment_list(comments, video_id, current_user, limit, offset)


@unprefixed_router.post("/videos/{video_id}/comments", response_model=CommentResponse, status_code=status.HTTP_201_CREATED)
def post_video_comment(
    video_id: UUID,
    request: CommentRequest,
    current_user: Actor = Depends(get_current_actor),
    comments: Comments = Depends(get_comments),
) -> CommentResponse:
    comment = _comment_errors(lambda: comments.post(video_id, current_user, request.text))
    return _own_comment(comments, comment, current_user)


@unprefixed_router.patch("/videos/{video_id}/comments/{comment_id}", response_model=CommentResponse)
def edit_video_comment(
    video_id: UUID,
    comment_id: UUID,
    request: CommentRequest,
    current_user: Actor = Depends(get_current_actor),
    comments: Comments = Depends(get_comments),
) -> CommentResponse:
    comment = _comment_errors(lambda: comments.edit(video_id, comment_id, current_user, request.text))
    return _own_comment(comments, comment, current_user)


@unprefixed_router.delete("/videos/{video_id}/comments/{comment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_video_comment(
    video_id: UUID,
    comment_id: UUID,
    current_user: Actor = Depends(get_current_actor),
    comments: Comments = Depends(get_comments),
) -> Response:
    _comment_errors(lambda: comments.delete(video_id, comment_id, current_user))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@unprefixed_router.get("/links/{code}/comments", response_model=CommentListResponse)
def list_linked_video_comments(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: Actor | None = Depends(get_optional_current_actor),
    grant: LinkGrant = Depends(get_grant_of_link),
    comments: Comments = Depends(get_comments_by_link),
) -> CommentListResponse:
    """Needs «ver» in the link. Every failure of the link is the same 404."""
    return _comment_list(comments, _linked_clip(grant), current_user, limit, offset, through_link=True)


@unprefixed_router.post("/links/{code}/comments", response_model=CommentResponse, status_code=status.HTTP_201_CREATED)
def post_linked_video_comment(
    request: CommentRequest,
    current_user: Actor = Depends(get_current_actor),
    grant: LinkGrant = Depends(get_grant_of_link),
    comments: Comments = Depends(get_comments_by_link),
) -> CommentResponse:
    """Needs «interactuar» in the link and a session (401 before looking at the link)."""
    comment = _comment_errors(lambda: comments.post(_linked_clip(grant), current_user, request.text), through_link=True)
    return _own_comment(comments, comment, current_user)
