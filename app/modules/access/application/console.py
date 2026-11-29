"""The rules as the backoffice manages them: every scope, with names instead of ids (B-068, phase C)."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from app.modules.access.application.rules import (
    AccessError,
    AccessPermissionError,
    ManageRules,
    RuleNotFoundError,
)
from app.modules.access.domain.ports import AccessRuleRepository, RuleTargets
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
    is_admin,
)
from app.shared.domain.actor import Actor


class TargetNotFoundError(AccessError):
    """The user, category, tag or clip a new rule names does not exist."""

    def __init__(self, what: ScopeType | SubjectType) -> None:
        super().__init__(str(what))
        self.what = what


@dataclass(frozen=True)
class RuleView:
    rule: AccessRule
    subject_name: str | None  # the username of a user subject
    scope_name: str | None  # the category, tag or clip; None for the instance or when it is gone


@dataclass(frozen=True)
class NewRule:
    """A rule as the backoffice form gives it: users by username, categories and tags by name, clips by id."""

    subject: SubjectType
    effect: Effect
    action: Action
    scope: ScopeType
    username: str = ""
    target: str = ""


class RulesConsole:
    """List, add and remove any rule, for admins.

    Why it exists:
        The API manages the rules of one clip; the backoffice manages all of them
        (plan answer). This turns names into ids and back through ``RuleTargets``
        and leaves permissions, duplicates and the audit to ``ManageRules``.

    Raises:
        AccessPermissionError: the actor is not an admin.
        TargetNotFoundError: a name or id of the form matches nothing.
        and whatever ``ManageRules`` raises.
    """

    def __init__(self, rules: AccessRuleRepository, manage_rules: ManageRules, targets: RuleTargets) -> None:
        self.rules = rules
        self.manage_rules = manage_rules
        self.targets = targets

    def list(self, actor: Actor) -> list[RuleView]:
        self._require_admin(actor)
        return [self._view(rule) for rule in self.rules.all()]

    def of_clip(self, actor: Actor, clip_id: UUID) -> list[RuleView]:
        """The rules of one clip, for the «Vídeos» detail."""
        clip = self.targets.clip(clip_id)
        if clip is None:
            return []
        return [self._view(rule) for rule in self.manage_rules.list(actor, Scope.clip(clip_id), clip)]

    def add(self, actor: Actor, new: NewRule) -> RuleView:
        self._require_admin(actor)
        scope, clip = self._scope(new)
        rule = self.manage_rules.add(actor, self._subject(new), new.effect, new.action, scope, clip)
        return self._view(rule)

    def remove(self, actor: Actor, rule_id: UUID) -> None:
        self._require_admin(actor)
        rule = self.rules.get(rule_id)
        if rule is None:
            raise RuleNotFoundError
        clip = self.targets.clip(rule.scope.id) if rule.scope.type == ScopeType.CLIP else None
        if rule.scope.type == ScopeType.CLIP and clip is None:
            # The clip is gone (the deletion flow drops its rules soon): an admin may still remove one.
            # No owner, so the removal is audited.
            clip = ClipFacts(id=rule.scope.id, owner_id=None)  # type: ignore[arg-type]
        self.manage_rules.remove(actor, rule_id, clip)

    def _require_admin(self, actor: Actor) -> None:
        if not is_admin(actor):
            raise AccessPermissionError

    def _subject(self, new: NewRule) -> Subject:
        if new.subject != SubjectType.USER:
            return Subject(new.subject)
        user_id = self.targets.user_id(new.username.strip())
        if user_id is None:
            raise TargetNotFoundError(SubjectType.USER)
        return Subject.user(user_id)

    def _scope(self, new: NewRule) -> tuple[Scope, ClipFacts | None]:
        text = new.target.strip()
        if new.scope == ScopeType.INSTANCE:
            return INSTANCE, None
        if new.scope == ScopeType.CLIP:
            try:
                clip = self.targets.clip(UUID(text))
            except ValueError:
                clip = None
            if clip is None:
                raise TargetNotFoundError(ScopeType.CLIP)
            return Scope.clip(clip.id), clip
        target_id = self.targets.scope_id(new.scope, text)
        if target_id is None:
            raise TargetNotFoundError(new.scope)
        return Scope(new.scope, target_id), None

    def _view(self, rule: AccessRule) -> RuleView:
        subject_name = self.targets.username(rule.subject.user_id) if rule.subject.type == SubjectType.USER else None
        scope_name = None if rule.scope.type == ScopeType.INSTANCE else self.targets.scope_name(rule.scope)
        return RuleView(rule, subject_name, scope_name)
