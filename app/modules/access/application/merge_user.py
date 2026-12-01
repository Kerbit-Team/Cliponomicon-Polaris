"""Moving a merged-away account's rules and links to the account that stays (B-082, decision 40)."""

from dataclasses import replace
from uuid import UUID

from app.modules.access.application.rule_text import ACTION_LABELS, SCOPE_LABELS
from app.modules.access.application.rules import forget_cached_decisions
from app.modules.access.domain.merge import RuleConflict, plan_rule_merge
from app.modules.access.domain.ports import (
    AccessDecisionCache,
    AccessRuleRepository,
    RuleTargets,
    TemporaryLinkRepository,
)
from app.modules.access.domain.rules import Effect, ScopeType, Subject
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)


class MergeAccessOfUser:
    """Runs ``access.user.merge``."""

    def __init__(
        self,
        rules: AccessRuleRepository,
        links: TemporaryLinkRepository,
        unit_of_work: UnitOfWork,
        cache: AccessDecisionCache | None = None,
    ) -> None:
        self.rules = rules
        self.links = links
        self.unit_of_work = unit_of_work
        self.cache = cache

    def execute(self, survivor_id: UUID, removed_id: UUID) -> list[RuleConflict]:
        """Give the removed account's rules (see ``plan_rule_merge``) and links to the survivor.

        Why it exists:
            A rule keeps its id, its author and its date: the author of a rule
            is history and is not reassigned (answer of 2026-11-30); the author
            of a link is, because it decides «mis enlaces». The cached
            decisions are dropped after the commit. Repeating it changes
            nothing more. Returns the conflicts it resolved.
        """
        survivor = Subject.user(survivor_id)
        plan = plan_rule_merge(
            survivor_id, self.rules.of_subject(survivor), self.rules.of_subject(Subject.user(removed_id))
        )
        for rule in plan.drop:
            self.rules.remove(rule.id)
        for rule in plan.move:
            self.rules.remove(rule.id)
            self.rules.add(replace(rule, subject=survivor))
        for rule in plan.block:
            self.rules.remove(rule.id)
            self.rules.add(replace(rule, effect=Effect.BLOCK))
        links = self.links.reassign_creator(removed_id, survivor_id)
        self.unit_of_work.commit()

        changed = len(plan.move) + len(plan.drop) + len(plan.block)
        if changed:
            forget_cached_decisions(self.cache)
        logger.info(
            "Access merged survivor_id=%s removed_id=%s moved=%s dropped=%s blocked=%s links=%s",
            survivor_id, removed_id, len(plan.move), len(plan.drop), len(plan.block), links,
        )
        return plan.conflicts


_EFFECT_VERBS = {Effect.ALLOW: "permite", Effect.BLOCK: "bloquea"}


class RuleConflictsOfMerge:
    """What the comparator warns about before a merge: rules of the two accounts that disagree."""

    def __init__(self, rules: AccessRuleRepository, targets: RuleTargets | None = None) -> None:
        self.rules = rules
        self.targets = targets

    def describe(self, survivor_id: UUID, removed_id: UUID) -> list[str]:
        """The conflicts as the comparator shows them: «Descargar en Vídeo «X»: …; queda bloqueado»."""
        return [self._text(conflict) for conflict in self.between(survivor_id, removed_id)]

    def _text(self, conflict: RuleConflict) -> str:
        kind = SCOPE_LABELS[conflict.scope.type]
        if conflict.scope.type == ScopeType.INSTANCE:
            scope = kind
        else:
            name = self.targets.scope_name(conflict.scope) if self.targets is not None else None
            scope = f"{kind} «{name}»" if name else f"{kind} borrado"
        return (
            f"{ACTION_LABELS[conflict.action]} en {scope}: la cuenta que se queda "
            f"{_EFFECT_VERBS[conflict.survivor_effect]} y la otra {_EFFECT_VERBS[conflict.removed_effect]}; "
            "queda bloqueado."
        )

    def between(self, survivor_id: UUID, removed_id: UUID) -> list[RuleConflict]:
        return plan_rule_merge(
            survivor_id,
            self.rules.of_subject(Subject.user(survivor_id)),
            self.rules.of_subject(Subject.user(removed_id)),
        ).conflicts
