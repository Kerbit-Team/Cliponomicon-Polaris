from uuid import UUID, uuid4

from sqlalchemy import and_, delete, false, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.access.application.rules import DuplicateRuleError
from app.modules.access.domain.ports import AccessRuleRepository
from app.modules.access.domain.rules import (
    INSTANCE,
    AccessRule,
    Action,
    ClipFacts,
    Effect,
    Scope,
    ScopeType,
    Subject,
    SubjectType,
)
from app.modules.access.infrastructure.models import NO_ID, AccessRuleModel
from app.shared.infrastructure.db.unit_of_work import flush_changes


def _id(value: UUID | None) -> str:
    return str(value) if value is not None else NO_ID


def _uuid(value: str | None) -> UUID | None:
    return UUID(value) if value else None


def _to_domain(model: AccessRuleModel) -> AccessRule:
    return AccessRule(
        subject=Subject(SubjectType(model.subject_type), _uuid(model.subject_id)),
        effect=Effect(model.effect),
        action=Action(model.action),
        scope=Scope(ScopeType(model.scope_type), _uuid(model.scope_id)),
        id=UUID(model.id),
        created_by=_uuid(model.created_by),
        created_at=model.created_at,
    )


def _is_subject(subject: Subject):
    return and_(AccessRuleModel.subject_type == subject.type.value, AccessRuleModel.subject_id == _id(subject.user_id))


def _is_scope(scope: Scope):
    return and_(AccessRuleModel.scope_type == scope.type.value, AccessRuleModel.scope_id == _id(scope.id))


def _any_subject(subjects: frozenset[Subject]):
    return or_(false(), *(_is_subject(subject) for subject in subjects))


class SqlAlchemyAccessRuleRepository(AccessRuleRepository):
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, rule: AccessRule) -> AccessRule:
        model = AccessRuleModel(
            id=str(rule.id or uuid4()),
            subject_type=rule.subject.type.value,
            subject_id=_id(rule.subject.user_id),
            effect=rule.effect.value,
            action=rule.action.value,
            scope_type=rule.scope.type.value,
            scope_id=_id(rule.scope.id),
            created_by=_id(rule.created_by) or None,
            created_at=rule.created_at,
        )
        self.session.add(model)
        try:
            flush_changes(self.session)
        except IntegrityError as error:
            # Two requests adding the same rule at once: the unique index stops the second one.
            raise DuplicateRuleError from error
        return _to_domain(model)

    def find(self, subject: Subject, action: Action, scope: Scope) -> AccessRule | None:
        model = self.session.scalar(
            select(AccessRuleModel).where(_is_subject(subject), AccessRuleModel.action == action.value, _is_scope(scope))
        )
        return _to_domain(model) if model is not None else None

    def get(self, rule_id: UUID) -> AccessRule | None:
        model = self.session.get(AccessRuleModel, str(rule_id))
        return _to_domain(model) if model is not None else None

    def remove(self, rule_id: UUID) -> None:
        self.session.execute(delete(AccessRuleModel).where(AccessRuleModel.id == str(rule_id)))
        flush_changes(self.session)

    def all(self) -> list[AccessRule]:
        models = self.session.scalars(select(AccessRuleModel).order_by(AccessRuleModel.created_at, AccessRuleModel.id))
        return [_to_domain(model) for model in models]

    def of_subject(self, subject: Subject) -> list[AccessRule]:
        models = self.session.scalars(
            select(AccessRuleModel).where(_is_subject(subject)).order_by(AccessRuleModel.created_at, AccessRuleModel.id)
        )
        return [_to_domain(model) for model in models]

    def of_scope(self, scope: Scope) -> list[AccessRule]:
        models = self.session.scalars(
            select(AccessRuleModel)
            .where(_is_scope(scope))
            .order_by(AccessRuleModel.created_at, AccessRuleModel.id)
        )
        return [_to_domain(model) for model in models]

    def touching(self, clip: ClipFacts, subjects: frozenset[Subject]) -> list[AccessRule]:
        scopes = [INSTANCE, Scope.clip(clip.id)]
        scopes += [Scope.category(category_id) for category_id in clip.category_ids]
        scopes += [Scope.tag(tag_id) for tag_id in clip.tag_ids]
        models = self.session.scalars(
            select(AccessRuleModel).where(_any_subject(subjects), or_(*(_is_scope(scope) for scope in scopes)))
        )
        return [_to_domain(model) for model in models]

    def for_listing(self, subjects: frozenset[Subject]) -> list[AccessRule]:
        models = self.session.scalars(
            select(AccessRuleModel).where(_any_subject(subjects), AccessRuleModel.action == Action.VIEW.value)
        )
        return [_to_domain(model) for model in models]

    def remove_of_clip(self, clip_id: UUID) -> int:
        result = self.session.execute(delete(AccessRuleModel).where(_is_scope(Scope.clip(clip_id))))
        flush_changes(self.session)
        return result.rowcount or 0
