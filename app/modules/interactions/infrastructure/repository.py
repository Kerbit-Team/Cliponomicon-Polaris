from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import case, delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.interactions.domain.interaction import VideoReaction
from app.modules.interactions.domain.comments import CommentPage, VideoComment
from app.modules.interactions.domain.merge import ReactionRow
from app.modules.interactions.domain.ports import (
    CommentRepository,
    InteractionMergeStore,
    InteractionRepository,
    ViewRepository,
)
from app.modules.interactions.domain.views import VideoView, ViewOrigin
from app.modules.interactions.infrastructure.mappers import video_reaction_model_to_domain
from app.modules.interactions.infrastructure.models import VideoFavoriteModel, VideoCommentModel, VideoReactionModel, VideoViewModel
from app.shared.infrastructure.db.unit_of_work import flush_changes


class SqlAlchemyInteractionRepository(InteractionRepository):
    def __init__(self, session: Session) -> None:
        self.session = session

    def add_favorite(self, video_id: UUID, user_id: UUID) -> bool:
        try:
            with self.session.begin_nested():  # only the repeated row is undone (B-105)
                self.session.add(VideoFavoriteModel(video_id=str(video_id), user_id=str(user_id)))
                self.session.flush()
        except IntegrityError:
            return False
        flush_changes(self.session)
        return True

    def remove_favorite(self, video_id: UUID, user_id: UUID) -> bool:
        result = self.session.execute(
            delete(VideoFavoriteModel).where(
                VideoFavoriteModel.video_id == str(video_id), VideoFavoriteModel.user_id == str(user_id)
            )
        )
        flush_changes(self.session)
        return bool(result.rowcount)

    def favorite_ids(self, user_id: UUID) -> list[UUID]:
        statement = (
            select(VideoFavoriteModel.video_id)
            .where(VideoFavoriteModel.user_id == str(user_id))
            .order_by(VideoFavoriteModel.created_at.desc(), VideoFavoriteModel.id)
        )
        return [UUID(video_id) for video_id in self.session.scalars(statement)]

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
        mine = select(VideoReactionModel).where(
            VideoReactionModel.video_id == str(video_id),
            VideoReactionModel.user_id == str(user_id),
            VideoReactionModel.reaction_type == reaction_type,
        )
        model = self.session.scalar(mine)
        if model is None:
            try:
                with self.session.begin_nested():  # only the repeated row is undone (B-105)
                    model = VideoReactionModel(video_id=str(video_id), user_id=str(user_id), reaction_type=reaction_type)
                    self.session.add(model)
                    self.session.flush()
            except IntegrityError:
                # Saved by another request meanwhile. In MySQL a plain read still sees the data as it was when this
                # transaction began, also when it refreshes the row; a locking one sees it.
                model = self.session.scalar(mine.with_for_update(read=True))
                if model is None:
                    raise
                return video_reaction_model_to_domain(model)
        flush_changes(self.session)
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

    def favorites_among(self, user_id: UUID, video_ids: list[UUID]) -> set[UUID]:
        if not video_ids:
            return set()
        statement = select(VideoFavoriteModel.video_id).where(
            VideoFavoriteModel.user_id == str(user_id),
            VideoFavoriteModel.video_id.in_([str(video_id) for video_id in video_ids]),
        )
        return {UUID(video_id) for video_id in self.session.scalars(statement)}

    def reaction_counts_by_video(self, video_ids: list[UUID]) -> dict[UUID, dict[str, int]]:
        if not video_ids:
            return {}
        rows = self.session.execute(
            select(VideoReactionModel.video_id, VideoReactionModel.reaction_type, func.count(VideoReactionModel.id))
            .where(VideoReactionModel.video_id.in_([str(video_id) for video_id in video_ids]))
            .group_by(VideoReactionModel.video_id, VideoReactionModel.reaction_type)
        )
        counts: dict[UUID, dict[str, int]] = {}
        for video_id, reaction_type, count in rows:
            counts.setdefault(UUID(video_id), {})[reaction_type] = count
        return counts


_UPSERT_BATCH = 500


def _upsert(session: Session, rows: list[dict], updates) -> None:
    """Insert ``rows`` into ``video_views``, or update the row of the same user and clip.

    Why it exists:
        Two plays of the same clip at once must both count, so the row is
        written in one statement instead of read and then written. MySQL and
        MariaDB spell it one way, PostgreSQL and SQLite (the tests) another. ``updates(existing, new)``
        gives the assignments, in order: MySQL applies them left to right on
        the already updated row, so a column that reads ``seen`` goes before
        ``seen``.
    """
    table = VideoViewModel.__table__
    dialect = session.get_bind().dialect.name
    for start in range(0, len(rows), _UPSERT_BATCH):
        batch = rows[start : start + _UPSERT_BATCH]
        if dialect in ("mysql", "mariadb"):
            from sqlalchemy.dialects.mysql import insert

            statement = insert(table).values(batch)
            statement = statement.on_duplicate_key_update(updates(table.c, statement.inserted))
        else:
            if dialect == "postgresql":
                from sqlalchemy.dialects.postgresql import insert
            else:
                from sqlalchemy.dialects.sqlite import insert

            statement = insert(table).values(batch)
            statement = statement.on_conflict_do_update(
                index_elements=["video_id", "user_id"], set_=dict(updates(table.c, statement.excluded))
            )
        session.execute(statement)
    flush_changes(session)


def _view_to_domain(model: VideoViewModel) -> VideoView:
    return VideoView(
        video_id=UUID(model.video_id),
        user_id=UUID(model.user_id),
        seen=model.seen,
        seen_at=model.seen_at,
        first_seen_at=model.first_seen_at,
        last_seen_at=model.last_seen_at,
        view_count=model.view_count,
        last_origin=ViewOrigin(model.last_origin) if model.last_origin else None,
        last_device=model.last_device,
    )


class SqlAlchemyViewRepository(ViewRepository):
    def __init__(self, session: Session) -> None:
        self.session = session

    def record_view(self, video_id: UUID, user_id: UUID, at: datetime, origin: ViewOrigin, device: str | None) -> None:
        row = {
            "id": str(uuid4()), "video_id": str(video_id), "user_id": str(user_id), "seen": True, "seen_at": at,
            "first_seen_at": at, "last_seen_at": at, "view_count": 1, "last_origin": origin.value, "last_device": device,
        }
        _upsert(
            self.session,
            [row],
            lambda old, new: [
                ("seen_at", case((old.seen.is_(True), old.seen_at), else_=new.seen_at)),  # before «seen»
                ("seen", new.seen),
                ("first_seen_at", func.coalesce(old.first_seen_at, new.first_seen_at)),
                ("last_seen_at", new.last_seen_at),
                ("view_count", old.view_count + 1),
                ("last_origin", new.last_origin),
                ("last_device", new.last_device),
            ],
        )

    def mark_seen(self, video_ids: list[UUID], user_id: UUID, at: datetime) -> None:
        rows = [
            {
                "id": str(uuid4()), "video_id": str(video_id), "user_id": str(user_id), "seen": True, "seen_at": at,
                "first_seen_at": None, "last_seen_at": None, "view_count": 0, "last_origin": None, "last_device": None,
            }
            for video_id in video_ids
        ]
        if rows:
            _upsert(
                self.session,
                rows,
                lambda old, new: [
                    ("seen_at", case((old.seen.is_(True), old.seen_at), else_=new.seen_at)),  # before «seen»
                    ("seen", new.seen),
                ],
            )

    def unmark(self, video_id: UUID, user_id: UUID) -> None:
        self.session.execute(
            update(VideoViewModel)
            .where(VideoViewModel.video_id == str(video_id), VideoViewModel.user_id == str(user_id))
            .values(seen=False)
        )
        flush_changes(self.session)

    def get(self, video_id: UUID, user_id: UUID) -> VideoView | None:
        model = self.session.scalar(
            select(VideoViewModel).where(
                VideoViewModel.video_id == str(video_id), VideoViewModel.user_id == str(user_id)
            )
        )
        return _view_to_domain(model) if model is not None else None

    def seen_at_by_video(self, user_id: UUID, video_ids: list[UUID]) -> dict[UUID, datetime | None]:
        if not video_ids:
            return {}
        rows = self.session.execute(
            select(VideoViewModel.video_id, VideoViewModel.seen_at).where(
                VideoViewModel.user_id == str(user_id),
                VideoViewModel.seen.is_(True),
                VideoViewModel.video_id.in_([str(video_id) for video_id in video_ids]),
            )
        )
        return {UUID(video_id): seen_at for video_id, seen_at in rows}

    def seen_ids(self, user_id: UUID) -> set[UUID]:
        statement = select(VideoViewModel.video_id).where(
            VideoViewModel.user_id == str(user_id), VideoViewModel.seen.is_(True)
        )
        return {UUID(video_id) for video_id in self.session.scalars(statement)}


def _comment_to_domain(model: VideoCommentModel) -> VideoComment:
    return VideoComment(
        id=UUID(model.id),
        video_id=UUID(model.video_id),
        author_id=UUID(model.author_id),
        text=model.text,
        created_at=model.created_at,
        parent_id=UUID(model.parent_id) if model.parent_id else None,
        edited_at=model.edited_at,
        deleted_at=model.deleted_at,
        deleted_by=UUID(model.deleted_by) if model.deleted_by else None,
    )


class SqlAlchemyCommentRepository(CommentRepository):
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, comment: VideoComment) -> VideoComment:
        self.session.add(
            VideoCommentModel(
                id=str(comment.id),
                video_id=str(comment.video_id),
                author_id=str(comment.author_id),
                parent_id=str(comment.parent_id) if comment.parent_id else None,
                text=comment.text,
                created_at=comment.created_at,
            )
        )
        flush_changes(self.session)
        return comment

    def get(self, comment_id: UUID) -> VideoComment | None:
        model = self.session.get(VideoCommentModel, str(comment_id))
        return _comment_to_domain(model) if model is not None else None

    def save(self, comment: VideoComment) -> None:
        model = self.session.get(VideoCommentModel, str(comment.id))
        if model is None:
            return
        model.text = comment.text
        model.edited_at = comment.edited_at
        model.deleted_at = comment.deleted_at
        model.deleted_by = str(comment.deleted_by) if comment.deleted_by else None
        flush_changes(self.session)

    def of_clip(self, video_id: UUID, limit: int, offset: int) -> CommentPage:
        condition = VideoCommentModel.video_id == str(video_id)
        models = self.session.scalars(
            select(VideoCommentModel)
            .where(condition)
            .order_by(VideoCommentModel.created_at, VideoCommentModel.id)
            .limit(limit)
            .offset(offset)
        ).all()
        total = self.session.scalar(select(func.count(VideoCommentModel.id)).where(condition)) or 0
        return CommentPage([_comment_to_domain(model) for model in models], total)

    def counts(self, video_ids: list[UUID]) -> dict[UUID, int]:
        if not video_ids:
            return {}
        rows = self.session.execute(
            select(VideoCommentModel.video_id, func.count(VideoCommentModel.id))
            .where(
                VideoCommentModel.video_id.in_([str(video_id) for video_id in video_ids]),
                VideoCommentModel.deleted_at.is_(None),
            )
            .group_by(VideoCommentModel.video_id)
        )
        return {UUID(video_id): count for video_id, count in rows}

    def newest_first(self) -> list[VideoComment]:
        models = self.session.scalars(
            select(VideoCommentModel).order_by(VideoCommentModel.created_at.desc(), VideoCommentModel.id)
        )
        return [_comment_to_domain(model) for model in models]


class SqlAlchemyInteractionMergeStore(InteractionMergeStore):
    """The rows of one user for an account merge (B-082)."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def favorites(self, user_id: UUID) -> dict[UUID, datetime]:
        rows = self.session.execute(
            select(VideoFavoriteModel.video_id, VideoFavoriteModel.created_at).where(
                VideoFavoriteModel.user_id == str(user_id)
            )
        )
        return {UUID(video_id): created_at for video_id, created_at in rows}

    def reactions(self, user_id: UUID) -> dict[UUID, list[ReactionRow]]:
        models = self.session.scalars(select(VideoReactionModel).where(VideoReactionModel.user_id == str(user_id)))
        grouped: dict[UUID, list[ReactionRow]] = {}
        for model in models:
            video_id = UUID(model.video_id)
            grouped.setdefault(video_id, []).append(
                ReactionRow(video_id, model.reaction_type, model.created_at, model.updated_at)
            )
        return grouped

    def views(self, user_id: UUID) -> dict[UUID, VideoView]:
        models = self.session.scalars(select(VideoViewModel).where(VideoViewModel.user_id == str(user_id)))
        return {UUID(model.video_id): _view_to_domain(model) for model in models}

    def drop_user_rows(self, user_id: UUID) -> None:
        for model in (VideoFavoriteModel, VideoReactionModel, VideoViewModel):
            self.session.execute(delete(model).where(model.user_id == str(user_id)))
        flush_changes(self.session)

    def put_favorite(self, user_id: UUID, video_id: UUID, created_at: datetime) -> bool:
        model = self.session.scalar(
            select(VideoFavoriteModel).where(
                VideoFavoriteModel.video_id == str(video_id), VideoFavoriteModel.user_id == str(user_id)
            )
        )
        if model is not None:
            model.created_at = created_at
        else:
            self.session.add(VideoFavoriteModel(video_id=str(video_id), user_id=str(user_id), created_at=created_at))
        added = model is None
        flush_changes(self.session)
        return added

    def put_reactions(self, user_id: UUID, video_id: UUID, rows: list[ReactionRow]) -> None:
        self.session.execute(
            delete(VideoReactionModel).where(
                VideoReactionModel.video_id == str(video_id), VideoReactionModel.user_id == str(user_id)
            )
        )
        for row in rows:
            self.session.add(
                VideoReactionModel(
                    video_id=str(video_id),
                    user_id=str(user_id),
                    reaction_type=row.reaction_type,
                    created_at=row.created_at,
                    updated_at=row.updated_at,
                )
            )
        flush_changes(self.session)

    def put_view(self, view: VideoView) -> None:
        self.session.execute(
            delete(VideoViewModel).where(
                VideoViewModel.video_id == str(view.video_id), VideoViewModel.user_id == str(view.user_id)
            )
        )
        self.session.add(
            VideoViewModel(
                video_id=str(view.video_id),
                user_id=str(view.user_id),
                seen=view.seen,
                seen_at=view.seen_at,
                first_seen_at=view.first_seen_at,
                last_seen_at=view.last_seen_at,
                view_count=view.view_count,
                last_origin=view.last_origin.value if view.last_origin else None,
                last_device=view.last_device,
            )
        )
        flush_changes(self.session)

    def reassign_comments(self, from_user_id: UUID, to_user_id: UUID) -> int:
        authored = self.session.execute(
            update(VideoCommentModel)
            .where(VideoCommentModel.author_id == str(from_user_id))
            .values(author_id=str(to_user_id))
        )
        deleted = self.session.execute(
            update(VideoCommentModel)
            .where(VideoCommentModel.deleted_by == str(from_user_id))
            .values(deleted_by=str(to_user_id))
        )
        flush_changes(self.session)
        return (authored.rowcount or 0) + (deleted.rowcount or 0)
