"""What becomes of a merged-away account's rules (B-082, decision 40: in a conflict, the block wins)."""

from dataclasses import dataclass, field
from uuid import UUID

from app.modules.access.domain.rules import AccessRule, Action, Effect, Scope, Subject


@dataclass(frozen=True)
class RuleConflict:
    """The two accounts have opposite rules for the same action and scope."""

    action: Action
    scope: Scope
    survivor_effect: Effect
    removed_effect: Effect


@dataclass(frozen=True)
class RuleMergePlan:
    # Rules of the removed account that pass to the survivor as they are.
    move: list[AccessRule] = field(default_factory=list)
    # Rules of the survivor that become a block, because the removed account had the block.
    block: list[AccessRule] = field(default_factory=list)
    # Rules of the removed account that go: the survivor has the same, or wins with its block.
    drop: list[AccessRule] = field(default_factory=list)
    conflicts: list[RuleConflict] = field(default_factory=list)


def plan_rule_merge(survivor_id: UUID, survivor_rules: list[AccessRule], removed_rules: list[AccessRule]) -> RuleMergePlan:
    """Sort the rules whose subject is the removed account.

    Why it exists:
        A rule is unique per subject, action and scope, so a removed rule for
        an action and scope the survivor already has cannot just change its
        subject. With the same effect it is a repeat and goes; with opposite
        effects the block wins (decision 40), and the comparator shows those
        conflicts before the merge is confirmed.
    """
    survivor = Subject.user(survivor_id)
    own = {(rule.action, rule.scope): rule for rule in survivor_rules if rule.subject == survivor}
    plan = RuleMergePlan()
    for rule in removed_rules:
        mine = own.get((rule.action, rule.scope))
        if mine is None:
            plan.move.append(rule)
            continue
        plan.drop.append(rule)
        if mine.effect != rule.effect:
            plan.conflicts.append(RuleConflict(rule.action, rule.scope, mine.effect, rule.effect))
            if rule.effect == Effect.BLOCK:
                plan.block.append(mine)
    return plan
