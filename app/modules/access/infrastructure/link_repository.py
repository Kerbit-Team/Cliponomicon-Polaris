from dataclasses import replace
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from app.modules.access.domain.links import LinkAudience, TemporaryLink
from app.modules.access.domain.ports import TemporaryLinkRepository
from app.modules.access.domain.rules import Action
from app.modules.access.infrastructure.models import TemporaryLinkModel
from app.shared.infrastructure.db.unit_of_work import flush_changes


def _to_domain(model: TemporaryLinkModel) -> TemporaryLink:
    return TemporaryLink(
        id=UUID(model.id),
        clip_id=UUID(model.clip_id),
        code_hash=model.code_hash,
        code_prefix=model.code_prefix,
        audience=LinkAudience(model.audience),
        actions=frozenset(Action(value) for value in model.actions.split(",")),
        expires_at=model.expires_at,
        revoked_at=model.revoked_at,
        created_by=UUID(model.created_by),
        created_at=model.created_at,
        uses=model.uses,
        last_used_at=model.last_used_at,
    )


def _newest_first(query):
    return query.order_by(TemporaryLinkModel.created_at.desc(), TemporaryLinkModel.id)


class SqlAlchemyTemporaryLinkRepository(TemporaryLinkRepository):
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, link: TemporaryLink) -> TemporaryLink:
        stored = replace(link, id=link.id or uuid4())
        self.session.add(
            TemporaryLinkModel(
                id=str(stored.id),
                clip_id=str(stored.clip_id),
                code_hash=stored.code_hash,
                code_prefix=stored.code_prefix,
                audience=stored.audience.value,
                actions=",".join(sorted(action.value for action in stored.actions)),
                expires_at=stored.expires_at,
                revoked_at=stored.revoked_at,
                created_by=str(stored.created_by),
                created_at=stored.created_at,
                uses=stored.uses,
                last_used_at=stored.last_used_at,
            )
        )
        flush_changes(self.session)
        return stored

    def get(self, link_id: UUID) -> TemporaryLink | None:
        model = self.session.get(TemporaryLinkModel, str(link_id))
        return _to_domain(model) if model is not None else None

    def save(self, link: TemporaryLink) -> None:
        model = self.session.get(TemporaryLinkModel, str(link.id))
        model.revoked_at = link.revoked_at
        model.uses = link.uses
        model.last_used_at = link.last_used_at
        flush_changes(self.session)

    def of_clip(self, clip_id: UUID) -> list[TemporaryLink]:
        models = self.session.scalars(_newest_first(select(TemporaryLinkModel).where(TemporaryLinkModel.clip_id == str(clip_id))))
        return [_to_domain(model) for model in models]

    def of_creator(self, user_id: UUID, limit: int, offset: int) -> tuple[list[TemporaryLink], int]:
        mine = TemporaryLinkModel.created_by == str(user_id)
        total = self.session.scalar(select(func.count()).select_from(TemporaryLinkModel).where(mine)) or 0
        models = self.session.scalars(_newest_first(select(TemporaryLinkModel).where(mine)).limit(limit).offset(offset))
        return [_to_domain(model) for model in models], total

    def remove_of_clip(self, clip_id: UUID) -> int:
        result = self.session.execute(delete(TemporaryLinkModel).where(TemporaryLinkModel.clip_id == str(clip_id)))
        flush_changes(self.session)
        return result.rowcount or 0

    def reassign_creator(self, from_user_id: UUID, to_user_id: UUID) -> int:
        result = self.session.execute(
            update(TemporaryLinkModel)
            .where(TemporaryLinkModel.created_by == str(from_user_id))
            .values(created_by=str(to_user_id))
        )
        flush_changes(self.session)
        return result.rowcount or 0

    def by_code_hash(self, code_hash: str) -> TemporaryLink | None:
        model = self.session.scalar(select(TemporaryLinkModel).where(TemporaryLinkModel.code_hash == code_hash))
        return _to_domain(model) if model is not None else None

    def record_use(self, link_id: UUID, at: datetime) -> None:
        self.session.execute(
            update(TemporaryLinkModel)
            .where(TemporaryLinkModel.id == str(link_id))
            .values(uses=TemporaryLinkModel.uses + 1, last_used_at=at)
        )
        flush_changes(self.session)

    def all(self) -> list[TemporaryLink]:
        return [_to_domain(model) for model in self.session.scalars(_newest_first(select(TemporaryLinkModel)))]

    def purge(self, before: datetime) -> int:
        result = self.session.execute(
            delete(TemporaryLinkModel).where(
                or_(TemporaryLinkModel.revoked_at < before, TemporaryLinkModel.expires_at < before)
            )
        )
        flush_changes(self.session)
        return result.rowcount or 0
