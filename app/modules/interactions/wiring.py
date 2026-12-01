from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import Depends
from sqlalchemy.orm import Session

from app.modules.access.public import CheckAccess, LinkGrant
from app.modules.access.wiring import get_check_access, get_link_grant
from app.modules.interactions.application.favorite_video import FavoriteVideo
from app.modules.interactions.application.react_to_video import ReactToVideo
from app.modules.interactions.application.comments import Comments, CommentsConsole
from app.modules.interactions.application.views import TrackViews
from app.modules.interactions.domain.ports import (
    AuthorNames,
    ClipLookup,
    CommentRepository,
    InteractionRepository,
    ViewRepository,
)
from app.modules.interactions.public import InteractionsSettings
from app.modules.interactions.infrastructure.repository import (
    SqlAlchemyCommentRepository,
    SqlAlchemyInteractionMergeStore,
    SqlAlchemyInteractionRepository,
    SqlAlchemyViewRepository,
)
from app.modules.videos.domain.ports import VideoRepository
from app.modules.settings.public import read_settings
from app.modules.videos.wiring import get_video_repository
from app.shared.infrastructure.db.session import SessionLocal, get_db
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from app.shared.domain.jobs import JobRoute
from app.modules.interactions.application.merge_user import MergeInteractionsOfUser
from app.modules.interactions.domain.jobs import MergeUserInteractions
from app.shared.infrastructure.db.types import utc_now
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.domain.audit import AuditLog
from app.shared.wiring import get_audit_log, get_unit_of_work


def get_interaction_repository(db: Session = Depends(get_db)) -> InteractionRepository:
    return SqlAlchemyInteractionRepository(db)


class _VideosClipLookup(ClipLookup):
    """``ClipLookup`` over the videos repository (wiring may use any module)."""

    def __init__(self, videos: VideoRepository) -> None:
        self.videos = videos

    def facts(self, video_id):
        from app.modules.videos.public import clip_facts

        video = self.videos.get_by_id(video_id)
        return clip_facts(video) if video is not None else None


def get_view_repository(db: Session = Depends(get_db)) -> ViewRepository:
    return SqlAlchemyViewRepository(db)


def get_track_views(
    video_repository: VideoRepository = Depends(get_video_repository),
    views: ViewRepository = Depends(get_view_repository),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    check_access: CheckAccess = Depends(get_check_access),
) -> TrackViews:
    return TrackViews(_VideosClipLookup(video_repository), views, unit_of_work, check_access, utc_now)


def get_favorite_video(
    video_repository: VideoRepository = Depends(get_video_repository),
    interaction_repository: InteractionRepository = Depends(get_interaction_repository),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    check_access: CheckAccess = Depends(get_check_access),
) -> FavoriteVideo:
    return FavoriteVideo(video_repository, interaction_repository, unit_of_work, check_access)


def get_react_to_video(
    video_repository: VideoRepository = Depends(get_video_repository),
    interaction_repository: InteractionRepository = Depends(get_interaction_repository),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    check_access: CheckAccess = Depends(get_check_access),
) -> ReactToVideo:
    return ReactToVideo(
        video_repository,
        interaction_repository,
        unit_of_work,
        lambda: read_settings(InteractionsSettings).max_reactions_per_user,
        check_access,
    )


# Through a temporary link (B-069): the same use cases, asking the link's grant instead of the ACL.
get_grant_of_link = get_link_grant  # the routes reach access's dependency through this wiring


def get_favorite_video_by_link(
    video_repository: VideoRepository = Depends(get_video_repository),
    interaction_repository: InteractionRepository = Depends(get_interaction_repository),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    grant: LinkGrant = Depends(get_link_grant),
) -> FavoriteVideo:
    return FavoriteVideo(video_repository, interaction_repository, unit_of_work, grant)


def get_react_to_video_by_link(
    video_repository: VideoRepository = Depends(get_video_repository),
    interaction_repository: InteractionRepository = Depends(get_interaction_repository),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    grant: LinkGrant = Depends(get_link_grant),
) -> ReactToVideo:
    return ReactToVideo(
        video_repository,
        interaction_repository,
        unit_of_work,
        lambda: read_settings(InteractionsSettings).max_reactions_per_user,
        grant,
    )


def get_track_views_by_link(
    video_repository: VideoRepository = Depends(get_video_repository),
    views: ViewRepository = Depends(get_view_repository),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    grant: LinkGrant = Depends(get_link_grant),
) -> TrackViews:
    return TrackViews(_VideosClipLookup(video_repository), views, unit_of_work, grant, utc_now)


# Comments (B-071).


class _AccountsAuthorNames(AuthorNames):
    """Usernames straight from the users table, in one query per page."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def usernames(self, user_ids):
        from uuid import UUID

        from sqlalchemy import select

        from app.modules.accounts.infrastructure.models import UserModel

        if not user_ids:
            return {}
        rows = self.session.execute(
            select(UserModel.id, UserModel.username).where(UserModel.id.in_([str(user_id) for user_id in user_ids]))
        )
        return {UUID(user_id): username for user_id, username in rows}


def get_comment_repository(db: Session = Depends(get_db)) -> CommentRepository:
    return SqlAlchemyCommentRepository(db)


def get_author_names(db: Session = Depends(get_db)) -> AuthorNames:
    return _AccountsAuthorNames(db)


def _max_comment_length() -> int:
    return read_settings(InteractionsSettings).max_comment_length


def _comments(video_repository, comments, authors, unit_of_work, check_access, audit) -> Comments:
    return Comments(
        _VideosClipLookup(video_repository), comments, authors, unit_of_work, check_access, audit, utc_now,
        _max_comment_length,
    )


def get_comments(
    video_repository: VideoRepository = Depends(get_video_repository),
    comments: CommentRepository = Depends(get_comment_repository),
    authors: AuthorNames = Depends(get_author_names),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    check_access: CheckAccess = Depends(get_check_access),
    audit: AuditLog = Depends(get_audit_log),
) -> Comments:
    return _comments(video_repository, comments, authors, unit_of_work, check_access, audit)


def get_comments_by_link(
    video_repository: VideoRepository = Depends(get_video_repository),
    comments: CommentRepository = Depends(get_comment_repository),
    authors: AuthorNames = Depends(get_author_names),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    grant: LinkGrant = Depends(get_link_grant),
    audit: AuditLog = Depends(get_audit_log),
) -> Comments:
    return _comments(video_repository, comments, authors, unit_of_work, grant, audit)


def build_comments_console(session: Session) -> CommentsConsole:
    from app.modules.access.wiring import get_check_access as check_access_of, get_access_rule_repository, get_decision_cache
    from app.shared.infrastructure.audit import SqlAlchemyAuditLog
    from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork

    comments, authors = SqlAlchemyCommentRepository(session), _AccountsAuthorNames(session)
    check_access = check_access_of(get_access_rule_repository(session), get_decision_cache())
    manage = _comments(
        get_video_repository(session), comments, authors, SqlAlchemyUnitOfWork(session), check_access,
        SqlAlchemyAuditLog(session),
    )
    return CommentsConsole(comments, authors, manage)


@contextmanager
def open_comments_console() -> Iterator[CommentsConsole]:
    """The «Comentarios» screen lives outside FastAPI's ``Depends``."""
    with SessionLocal() as session:
        yield build_comments_console(session)


def _merge_user_interactions(order: MergeUserInteractions) -> None:
    with SessionLocal() as session:
        MergeInteractionsOfUser(SqlAlchemyInteractionMergeStore(session), SqlAlchemyUnitOfWork(session)).execute(
            order.survivor_id, order.removed_id, read_settings(InteractionsSettings).max_reactions_per_user
        )


# The orders interactions runs; app.bootstrap gives them to the job runner.
JOB_ROUTES = (JobRoute(MergeUserInteractions, _merge_user_interactions),)
