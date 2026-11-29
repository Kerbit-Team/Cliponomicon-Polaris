"""Access rules and the decision they lead to (decision 27, plan `docs/plans/archive/2026-11-28-acl.md`)."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from app.shared.domain.actor import Actor, Role


class SubjectType(StrEnum):
    USER = "user"
    ANONYMOUS = "anonymous"  # without a session
    REGISTERED = "registered"  # any user with a session


class Effect(StrEnum):
    ALLOW = "allow"
    BLOCK = "block"


class Action(StrEnum):
    VIEW = "view"  # appear in listings, open and play
    DOWNLOAD = "download"
    INTERACT = "interact"  # comment, react, favorite
    EMBED = "embed"  # Discord and other sites (decision 43)


class ScopeType(StrEnum):
    INSTANCE = "instance"
    CATEGORY = "category"
    TAG = "tag"
    CLIP = "clip"


class InvalidRuleError(ValueError):
    """A subject or a scope whose id does not match its type."""


@dataclass(frozen=True)
class Subject:
    type: SubjectType
    user_id: UUID | None = None

    def __post_init__(self) -> None:
        if (self.type == SubjectType.USER) != (self.user_id is not None):
            raise InvalidRuleError("a user subject needs its user id; the others take none")

    @classmethod
    def user(cls, user_id: UUID) -> "Subject":
        return cls(SubjectType.USER, user_id)


ANONYMOUS = Subject(SubjectType.ANONYMOUS)
REGISTERED = Subject(SubjectType.REGISTERED)


@dataclass(frozen=True)
class Scope:
    type: ScopeType
    id: UUID | None = None

    def __post_init__(self) -> None:
        if (self.type == ScopeType.INSTANCE) != (self.id is None):
            raise InvalidRuleError("the instance scope takes no id; the others need one")

    @classmethod
    def clip(cls, clip_id: UUID) -> "Scope":
        return cls(ScopeType.CLIP, clip_id)

    @classmethod
    def category(cls, category_id: UUID) -> "Scope":
        return cls(ScopeType.CATEGORY, category_id)

    @classmethod
    def tag(cls, tag_id: UUID) -> "Scope":
        return cls(ScopeType.TAG, tag_id)


INSTANCE = Scope(ScopeType.INSTANCE)


@dataclass(frozen=True)
class AccessRule:
    subject: Subject
    effect: Effect
    action: Action
    scope: Scope
    id: UUID | None = None
    created_by: UUID | None = None
    created_at: datetime | None = None


@dataclass(frozen=True)
class RuleSpec:
    """A rule still without its scope: what a client sends for one clip (upload, clip rules)."""

    subject: Subject
    effect: Effect
    action: Action


@dataclass(frozen=True)
class ClipFacts:
    """What ``access`` needs to know about a clip; the caller brings it, ``access`` never reads ``videos``."""

    id: UUID
    owner_id: UUID
    category_ids: frozenset[UUID] = frozenset()
    tag_ids: frozenset[UUID] = frozenset()


def is_admin(actor: Actor | None) -> bool:
    return actor is not None and actor.role in {Role.ADMIN, Role.SUPER_ADMIN}


def subjects_of(actor: Actor | None) -> frozenset[Subject]:
    """The subjects whose rules apply to ``actor``: anonymous, or registered plus its own name."""
    if actor is None:
        return frozenset({ANONYMOUS})
    return frozenset({REGISTERED, Subject.user(actor.id)})


def _verdict(rules: list[AccessRule]) -> bool:
    # Inside one level, rules naming the user win over the group ones; among those, a block wins.
    named = [rule for rule in rules if rule.subject.type == SubjectType.USER]
    return not any(rule.effect == Effect.BLOCK for rule in (named or rules))


def _catalog_scopes(clip: ClipFacts) -> frozenset[Scope]:
    return frozenset(
        {Scope.category(category_id) for category_id in clip.category_ids}
        | {Scope.tag(tag_id) for tag_id in clip.tag_ids}
    )


def _decide_action(rules: Iterable[AccessRule], actor: Actor | None, action: Action, clip: ClipFacts) -> bool:
    subjects = subjects_of(actor)
    applicable = [rule for rule in rules if rule.action == action and rule.subject in subjects]
    catalog = _catalog_scopes(clip)
    levels = (
        lambda scope: scope == Scope.clip(clip.id),
        lambda scope: scope in catalog,
        lambda scope: scope == INSTANCE,
    )
    for in_level in levels:
        matching = [rule for rule in applicable if in_level(rule.scope)]
        if matching:
            return _verdict(matching)
    return True


def decide(rules: Iterable[AccessRule], actor: Actor | None, action: Action, clip: ClipFacts) -> bool:
    """Whether ``actor`` may do ``action`` on ``clip`` under ``rules``.

    Why it exists:
        The precedence of decision 27 lives only here, so every caller
        (listings, detail, files, interactions) answers the same:

        - the owner of the clip and the admins may do everything;
        - an action other than «view» needs «view» first;
        - the level nearest to the clip that has rules for the actor decides:
          the clip, then its categories and tags together, then the instance;
        - inside that level, rules naming the user win over the anonymous or
          registered ones, and among those a block wins;
        - without any rule, it is allowed.

        ``rules`` may hold more than the clip needs; the ones that do not touch
        it are ignored.
    """
    if actor is not None and (actor.id == clip.owner_id or is_admin(actor)):
        return True
    rules = list(rules)
    if action != Action.VIEW and not _decide_action(rules, actor, Action.VIEW, clip):
        return False
    return _decide_action(rules, actor, action, clip)


@dataclass(frozen=True)
class ViewFilter:
    """«Can view» for every clip at once, in the shape a SQL listing can apply (decision 27b).

    A clip is visible when the actor owns it, the actor is an admin, or:
    it is in ``allowed_clips``; or it is not in ``blocked_clips`` and its
    categories and tags let it through (see ``catalog_admits``).

    The catalog sets are split between rules naming the user (``named_*``) and
    group rules (``group_*``), because in a level the named ones win: a clip
    touched by any named scope is decided by those alone.
    """

    owner_id: UUID | None = None
    everything: bool = False
    instance_allows: bool = True
    allowed_clips: frozenset[UUID] = frozenset()
    blocked_clips: frozenset[UUID] = frozenset()
    named_allowed: frozenset[Scope] = frozenset()
    named_blocked: frozenset[Scope] = frozenset()
    group_allowed: frozenset[Scope] = frozenset()
    group_blocked: frozenset[Scope] = frozenset()

    def catalog_admits(self, scopes: frozenset[Scope]) -> bool:
        if scopes & self.named_blocked:
            return False
        if scopes & self.named_allowed:
            return True
        if scopes & self.group_blocked:
            return False
        if scopes & self.group_allowed:
            return True
        return self.instance_allows

    def admits(self, clip: ClipFacts) -> bool:
        """The same answer as ``decide(..., Action.VIEW, clip)``; the SQL of ``videos`` mirrors it."""
        if self.everything or clip.owner_id == self.owner_id:
            return True
        if clip.id in self.allowed_clips:
            return True
        if clip.id in self.blocked_clips:
            return False
        return self.catalog_admits(_catalog_scopes(clip))


def view_filter(rules: Iterable[AccessRule], actor: Actor | None) -> ViewFilter:
    """Turn the «view» rules that apply to ``actor`` into a ``ViewFilter``."""
    if is_admin(actor):
        return ViewFilter(owner_id=actor.id, everything=True)
    subjects = subjects_of(actor)
    by_scope: dict[Scope, list[AccessRule]] = {}
    for rule in rules:
        if rule.action == Action.VIEW and rule.subject in subjects:
            by_scope.setdefault(rule.scope, []).append(rule)

    allowed_clips: set[UUID] = set()
    blocked_clips: set[UUID] = set()
    named_allowed: set[Scope] = set()
    named_blocked: set[Scope] = set()
    group_allowed: set[Scope] = set()
    group_blocked: set[Scope] = set()
    instance_allows = True
    for scope, scope_rules in by_scope.items():
        if scope.type == ScopeType.INSTANCE:
            instance_allows = _verdict(scope_rules)
        elif scope.type == ScopeType.CLIP:
            (allowed_clips if _verdict(scope_rules) else blocked_clips).add(scope.id)
        else:
            named = [rule for rule in scope_rules if rule.subject.type == SubjectType.USER]
            group = [rule for rule in scope_rules if rule.subject.type != SubjectType.USER]
            if named:
                (named_allowed if _verdict(named) else named_blocked).add(scope)
            if group:
                (group_allowed if _verdict(group) else group_blocked).add(scope)
    return ViewFilter(
        owner_id=actor.id if actor is not None else None,
        instance_allows=instance_allows,
        allowed_clips=frozenset(allowed_clips),
        blocked_clips=frozenset(blocked_clips),
        named_allowed=frozenset(named_allowed),
        named_blocked=frozenset(named_blocked),
        group_allowed=frozenset(group_allowed),
        group_blocked=frozenset(group_blocked),
    )


def can_manage(actor: Actor, scope: Scope, clip_owner_id: UUID | None) -> bool:
    """The owner manages the rules of its clips; admins manage every rule (B-068)."""
    if is_admin(actor):
        return True
    return scope.type == ScopeType.CLIP and clip_owner_id is not None and actor.id == clip_owner_id
