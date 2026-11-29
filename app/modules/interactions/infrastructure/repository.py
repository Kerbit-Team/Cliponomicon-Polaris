from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.modules.access.public import ViewFilter
from app.modules.interactions.domain.interaction import VideoReaction
from app.modules.interactions.domain.ports import InteractionRepository
from app.modules.interactions.infrastructure.mappers import video_reaction_model_to_domain
from app.modules.interactions.infrastructure.models import VideoFavoriteModel, VideoReactionModel
from app.modules.videos.domain.ports import VideoListResult
from app.modules.videos.infrastructure.mappers import video_model_to_domain
from app.modules.videos.infrastructure.access_filter import access_condition  # B-099, see .importlinter
from app.modules.videos.infrastructure.models import (
    VideoCategoryAssignmentModel,
    VideoModel,
    VideoTagAssignmentModel,
)
from app.shared.infrastructure.db.unit_of_work import flush_changes


class SqlAlchemyInteractionRepository(InteractionRepository):
    def __init__(self, session: Session) -> None:
        self.session = session

    def add_favorite(self, video_id: UUID, user_id: UUID) -> None:
        model = VideoFavoriteModel(video_id=str(video_id), user_id=str(user_id))
        video_model = self.session.scalar(
            select(VideoModel).where(VideoModel.id == str(video_id))
        )
        if video_model is None:
            return

        self.session.add(model)
        try:
            self.session.flush()
        except IntegrityError:
            self.session.rollback()
            return

        video_model.favorite_count += 1
        flush_changes(self.session)

    def remove_favorite(self, video_id: UUID, user_id: UUID) -> None:
        model = self.session.scalar(
            select(VideoFavoriteModel).where(
                VideoFavoriteModel.video_id == str(video_id),
                VideoFavoriteModel.user_id == str(user_id),
            )
        )
        if model is None:
            return

        video_model = self.session.scalar(
            select(VideoModel).where(VideoModel.id == str(video_id))
        )
        self.session.delete(model)
        if video_model is not None:
            video_model.favorite_count = max(video_model.favorite_count - 1, 0)
        flush_changes(self.session)

    def list_favorites(
        self,
        *,
        user_id: UUID,
        access: ViewFilter | None,
        limit: int,
        offset: int,
    ) -> VideoListResult:
        conditions = [VideoFavoriteModel.user_id == str(user_id)]
        if access is not None:
            conditions.append(access_condition(access))
        statement = (
            select(VideoModel)
            .join(VideoFavoriteModel, VideoFavoriteModel.video_id == VideoModel.id)
            .where(*conditions)
            .options(
                selectinload(VideoModel.category_assignments).selectinload(
                    VideoCategoryAssignmentModel.category,
                ),
                selectinload(VideoModel.tag_assignments).selectinload(
                    VideoTagAssignmentModel.tag,
                ),
                selectinload(VideoModel.variants),
                selectinload(VideoModel.processing_errors),
                selectinload(VideoModel.owner),
            )
            .order_by(VideoFavoriteModel.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        count_statement = (
            select(func.count(VideoFavoriteModel.id))
            .join(VideoModel, VideoFavoriteModel.video_id == VideoModel.id)
            .where(*conditions)
        )
        models = self.session.scalars(statement).all()
        total = self.session.scalar(count_statement) or 0

        return VideoListResult(
            items=[video_model_to_domain(model) for model in models],
            total=total,
        )

    def is_favorite(self, video_id: UUID, user_id: UUID) -> bool:
        statement = select(VideoFavoriteModel.id).where(
            VideoFavoriteModel.video_id == str(video_id),
            VideoFavoriteModel.user_id == str(user_id),
        )

        return self.session.scalar(statement) is not None

    def set_reaction(
        self,
        video_id: UUID,
        user_id: UUID,
        reaction_type: str,
    ) -> VideoReaction:
        model = self.session.scalar(
            select(VideoReactionModel).where(
                VideoReactionModel.video_id == str(video_id),
                VideoReactionModel.user_id == str(user_id),
                VideoReactionModel.reaction_type == reaction_type,
            )
        )
        if model is None:
            model = VideoReactionModel(
                video_id=str(video_id),
                user_id=str(user_id),
                reaction_type=reaction_type,
            )
            self.session.add(model)

        try:
            flush_changes(self.session)
        except IntegrityError:
            self.session.rollback()
            model = self.session.scalar(
                select(VideoReactionModel).where(
                    VideoReactionModel.video_id == str(video_id),
                    VideoReactionModel.user_id == str(user_id),
                    VideoReactionModel.reaction_type == reaction_type,
                )
            )
            if model is None:
                raise
        self.session.refresh(model)

        return video_reaction_model_to_domain(model)

    def remove_reaction(self, video_id: UUID, user_id: UUID) -> None:
        models = self.session.scalars(
            select(VideoReactionModel).where(
                VideoReactionModel.video_id == str(video_id),
                VideoReactionModel.user_id == str(user_id),
            )
        ).all()
        if not models:
            return

        for model in models:
            self.session.delete(model)
        flush_changes(self.session)

    def count_user_reactions(self, video_id: UUID, user_id: UUID) -> int:
        statement = select(func.count(VideoReactionModel.id)).where(
            VideoReactionModel.video_id == str(video_id),
            VideoReactionModel.user_id == str(user_id),
        )

        return self.session.scalar(statement) or 0

    def has_user_reaction(
        self,
        video_id: UUID,
        user_id: UUID,
        reaction_type: str,
    ) -> bool:
        statement = select(VideoReactionModel.id).where(
            VideoReactionModel.video_id == str(video_id),
            VideoReactionModel.user_id == str(user_id),
            VideoReactionModel.reaction_type == reaction_type,
        )

        return self.session.scalar(statement) is not None

    def get_reaction_counts(self, video_id: UUID) -> dict[str, int]:
        statement = (
            select(VideoReactionModel.reaction_type, func.count(VideoReactionModel.id))
            .where(VideoReactionModel.video_id == str(video_id))
            .group_by(VideoReactionModel.reaction_type)
        )

        return {reaction_type: count for reaction_type, count in self.session.execute(statement)}
