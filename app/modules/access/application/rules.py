"""Decide and manage the access rules (B-068)."""

from collections.abc import Callable
from datetime import datetime
from uuid import UUID

import hashlib

from app.modules.access.domain.ports import (
    AccessDecisionCache,
    AccessRuleRepository,
    DecisionCacheUnavailable,
    TemporaryLinkRepository,
    UserDirectory,
)
from app.modules.access.domain.rules import (
    AccessRule,
    Action,
    ClipFacts,
    Effect,
    Scope,
    ScopeType,
    Subject,
    SubjectType,
    ViewFilter,
    can_manage,
    decide,
    subjects_of,
    view_filter,
)
from app.shared.domain.actor import Actor
from app.shared.domain.audit import AuditEntry, AuditLog
from app.shared.domain.messaging import Outbox
from app.modules.access.domain.events import RulesChanged
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)


class AccessError(Exception):
    pass


class AccessPermissionError(AccessError):
    """The actor may not manage the rules of that scope."""


class RuleNotFoundError(AccessError):
    pass


class DuplicateRuleError(AccessError):
    """There is already a rule with that subject, action and scope."""


class UnknownUserError(AccessError):
    """A rule names a user the instance does not have (phase C answer: rejected, 422)."""


class MissingClipError(AccessError):
    """A clip scope needs the facts of its clip, to know who owns it."""


def _actor_key(actor: Actor | None) -> str:
    # The role is part of it: an admin sees everything, and a role change must not reuse an old answer.
    return "anonymous" if actor is None else f"{actor.id}:{actor.role.value}"


def _decision_key(actor: Actor | None, action: Action, clip: ClipFacts) -> str:
    # The clip's owner, categories and tags are part of it: editing the clip changes the answer.
    facts = ",".join(
        [str(clip.id), str(clip.owner_id), *sorted(map(str, clip.category_ids)), "|", *sorted(map(str, clip.tag_ids))]
    )
    return hashlib.sha256(f"{_actor_key(actor)}:{action.value}:{facts}".encode()).hexdigest()


class CheckAccess:
    """The ACL's answers, from the cache when it has them (decision 27c).

    Why it exists:
        Listings and file routes ask on every request. Without a cache, or when
        it fails, the answer comes from the database and the failure is logged
        (decision 26): access never depends on Redis being up.
    """

    def __init__(self, rules: AccessRuleRepository, cache: AccessDecisionCache | None = None) -> None:
        self.rules = rules
        self.cache = cache

    def can(self, actor: Actor | None, action: Action, clip: ClipFacts) -> bool:
        key = _decision_key(actor, action, clip)
        generation = self._ask(lambda: self.cache.generation())  # before the rules are read
        cached = self._ask(lambda: self.cache.decision(generation, key)) if generation is not None else None
        if cached is not None:
            return cached
        allowed = decide(self.rules.touching(clip, subjects_of(actor)), actor, action, clip)
        if generation is not None:
            self._ask(lambda: self.cache.store_decision(generation, key, allowed))
        return allowed

    def view_filter(self, actor: Actor | None) -> ViewFilter:
        key = _actor_key(actor)
        generation = self._ask(lambda: self.cache.generation())  # before the rules are read
        cached = self._ask(lambda: self.cache.view_filter(generation, key)) if generation is not None else None
        if cached is not None:
            return cached
        access = view_filter(self.rules.for_listing(subjects_of(actor)), actor)
        if generation is not None:
            self._ask(lambda: self.cache.store_view_filter(generation, key, access))
        return access

    def _ask(self, call):
        if self.cache is None:
            return None
        try:
            return call()
        except DecisionCacheUnavailable as error:
            logger.warning("Access decision cache unavailable, deciding from the database error=%s", error)
            return None


def forget_cached_decisions(cache: AccessDecisionCache | None) -> None:
    """Drop every cached answer after a rule change is committed (decision 27c)."""
    if cache is None:
        return
    try:
        cache.forget_all()
    except DecisionCacheUnavailable as error:
        # Answers already cached may last until their TTL (5 min); the log says so.
        logger.error("Access decision cache not flushed after a rule change, answers may be stale up to 5 min error=%s", error)


def _describe(rule: AccessRule) -> dict:
    return {
        "subject": rule.subject.type.value,
        "user_id": str(rule.subject.user_id) if rule.subject.user_id else None,
        "effect": rule.effect.value,
        "action": rule.action.value,
        "scope": rule.scope.type.value,
        "scope_id": str(rule.scope.id) if rule.scope.id else None,
    }


class ManageRules:
    def __init__(
        self,
        rules: AccessRuleRepository,
        unit_of_work: UnitOfWork,
        audit: AuditLog,
        now: Callable[[], datetime],
        users: UserDirectory,
        cache: AccessDecisionCache | None = None,
        outbox: Outbox | None = None,
    ) -> None:
        self.cache = cache
        self.outbox = outbox
        self.rules = rules
        self.unit_of_work = unit_of_work
        self.audit = audit
        self.now = now
        self.users = users

    def list(self, actor: Actor, scope: Scope, clip: ClipFacts | None = None) -> list[AccessRule]:
        self._require(actor, scope, clip)
        return self.rules.of_scope(scope)

    def add(
        self,
        actor: Actor,
        subject: Subject,
        effect: Effect,
        action: Action,
        scope: Scope,
        clip: ClipFacts | None = None,
    ) -> AccessRule:
        """Add a rule; audited unless an owner changes its own clip.

        Why it exists:
            Owners manage the rules of their clips and admins every rule. A
            clip scope comes with the facts of its clip, so ``access`` knows
            the owner without reading ``videos``.

        Raises:
            MissingClipError: a clip scope without its clip.
            AccessPermissionError: the actor may not manage that scope.
            DuplicateRuleError: that subject, action and scope already have a rule.
            UnknownUserError: the rule names a user the instance does not have.
        """
        rule = self.stage(actor, subject, effect, action, scope, clip)
        self.unit_of_work.commit()
        self.rules_saved()
        return rule

    def rules_saved(self) -> None:
        """Call after committing rules added with ``stage``, so no cached answer outlives them."""
        forget_cached_decisions(self.cache)

    def stage(
        self,
        actor: Actor,
        subject: Subject,
        effect: Effect,
        action: Action,
        scope: Scope,
        clip: ClipFacts | None = None,
    ) -> AccessRule:
        """Like ``add``, without the commit: the caller saves the rule with its own change.

        The upload uses it, so a clip and its rules are saved together and the
        clip is never visible without them.
        """
        self._require(actor, scope, clip)
        if subject.type == SubjectType.USER and not self.users.exists(subject.user_id):
            raise UnknownUserError
        if self.rules.find(subject, action, scope) is not None:
            raise DuplicateRuleError
        rule = self.rules.add(
            AccessRule(subject, effect, action, scope, created_by=actor.id, created_at=self.now())
        )
        self._audit(actor, "access.rule.create", rule, clip)
        self._announce(rule, clip)
        logger.info("Access rule added rule_id=%s %s", rule.id, " ".join(f"{k}={v}" for k, v in _describe(rule).items()))
        return rule

    def remove(self, actor: Actor, rule_id: UUID, clip: ClipFacts | None = None) -> None:
        """Delete a rule, audited like ``add``. Raises like ``add``, or ``RuleNotFoundError``."""
        rule = self.rules.get(rule_id)
        if rule is None:
            raise RuleNotFoundError
        if clip is not None and rule.scope != Scope.clip(clip.id):
            raise RuleNotFoundError  # a rule asked for through another clip
        self._require(actor, rule.scope, clip)
        self.rules.remove(rule_id)
        self._audit(actor, "access.rule.delete", rule, clip)
        self._announce(rule, clip)
        self.unit_of_work.commit()
        self.rules_saved()
        logger.info("Access rule removed rule_id=%s", rule_id)

    def _require(self, actor: Actor, scope: Scope, clip: ClipFacts | None) -> None:
        if scope.type == ScopeType.CLIP and (clip is None or clip.id != scope.id):
            raise MissingClipError
        if not can_manage(actor, scope, clip.owner_id if clip is not None else None):
            raise AccessPermissionError

    def _announce(self, rule: AccessRule, clip: ClipFacts | None) -> None:
        # In the same transaction as the rule. None only in code that does not need it (some tests).
        if self.outbox is None:
            return
        self.outbox.add(
            RulesChanged(
                scope_type=rule.scope.type.value,
                scope_id=rule.scope.id,
                clip_owner_id=clip.owner_id if rule.scope.type == ScopeType.CLIP and clip is not None else None,
            )
        )

    def _audit(self, actor: Actor, action: str, rule: AccessRule, clip: ClipFacts | None) -> None:
        # Like the other audited actions: an owner changing its own clip is not audited, an admin acting
        # on someone else's clip or on the instance, a category or a tag is.
        if clip is not None and clip.owner_id == actor.id:
            return
        self.audit.record(
            AuditEntry(
                actor_id=actor.id,
                actor_name=actor.display_name,
                action=action,
                entity_type="access_rule",
                entity_id=str(rule.id),
                metadata=_describe(rule),
            )
        )


class DeleteClipRules:
    """Forget the rules and the temporary links of a deleted clip (order ``access.clip_rules.delete``)."""

    def __init__(
        self,
        rules: AccessRuleRepository,
        unit_of_work: UnitOfWork,
        cache: AccessDecisionCache | None = None,
        links: TemporaryLinkRepository | None = None,
    ) -> None:
        self.rules = rules
        self.unit_of_work = unit_of_work
        self.cache = cache
        self.links = links

    def execute(self, clip_id: UUID) -> int:
        """Repeating it deletes nothing more (the job may run twice). Returns the rules removed."""
        removed = self.rules.remove_of_clip(clip_id)
        links = self.links.remove_of_clip(clip_id) if self.links is not None else 0
        self.unit_of_work.commit()
        if removed:
            forget_cached_decisions(self.cache)
        if removed or links:
            logger.info("Access rules and links of a deleted clip removed clip_id=%s rules=%s links=%s", clip_id, removed, links)
        return removed
