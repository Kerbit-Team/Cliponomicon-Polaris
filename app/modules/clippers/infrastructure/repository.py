from uuid import UUID

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.modules.clippers.domain.ports import ClipperPage, ClipperProfileRepository
from app.modules.clippers.domain.profiles import ClipperProfile
from app.modules.clippers.infrastructure.models import ClipperProfileModel
from app.shared.infrastructure.db.search import matches_text
from app.shared.infrastructure.db.unit_of_work import flush_changes


def _id(value) -> UUID | None:
    return UUID(value) if value else None


def _domain(model: ClipperProfileModel) -> ClipperProfile:
    return ClipperProfile(
        user_id=UUID(model.user_id),
        username=model.username,
        display_name=model.display_name,
        clip_count=model.clip_count,
        star_category_id=_id(model.star_category_id),
        star_clip_id=_id(model.star_clip_id),
        last_clip_at=model.last_clip_at,
    )


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class SqlAlchemyClipperProfileRepository(ClipperProfileRepository):
    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, user_id: UUID) -> ClipperProfile | None:
        model = self.session.get(ClipperProfileModel, str(user_id))
        return _domain(model) if model is not None else None

    def save(self, profile: ClipperProfile) -> None:
        model = self.session.get(ClipperProfileModel, str(profile.user_id))
        if model is None:
            model = ClipperProfileModel(user_id=str(profile.user_id))
            self.session.add(model)
        model.username = profile.username
        model.display_name = profile.display_name
        model.clip_count = profile.clip_count
        model.star_category_id = str(profile.star_category_id) if profile.star_category_id else None
        model.star_clip_id = str(profile.star_clip_id) if profile.star_clip_id else None
        model.last_clip_at = profile.last_clip_at
        flush_changes(self.session)

    def remove(self, user_id: UUID) -> None:
        self.session.execute(delete(ClipperProfileModel).where(ClipperProfileModel.user_id == str(user_id)))

    def user_ids(self) -> set[UUID]:
        return {UUID(user_id) for user_id in self.session.scalars(select(ClipperProfileModel.user_id))}

    def list_visible(self, query: str | None, limit: int, offset: int) -> ClipperPage:
        conditions = [ClipperProfileModel.clip_count > 0]
        if query:
            pattern = f"%{_escape_like(query)}%"
            conditions.append(
                or_(
                    matches_text(ClipperProfileModel.username, pattern, escape="\\"),
                    matches_text(ClipperProfileModel.display_name, pattern, escape="\\"),
                )
            )
        models = self.session.scalars(
            select(ClipperProfileModel)
            .where(*conditions)
            .order_by(ClipperProfileModel.clip_count.desc(), ClipperProfileModel.username, ClipperProfileModel.user_id)
            .limit(limit)
            .offset(offset)
        )
        total = self.session.scalar(select(func.count()).select_from(ClipperProfileModel).where(*conditions)) or 0
        return ClipperPage([_domain(model) for model in models], total)
