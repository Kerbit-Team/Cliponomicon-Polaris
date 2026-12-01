"""The rules and links of two merged accounts (B-082, decision 40: in a conflict, the block wins)."""

from datetime import datetime, timedelta
from uuid import uuid4

import pytest

from app.modules.access.application.merge_user import MergeAccessOfUser, RuleConflictsOfMerge
from app.modules.access.domain.links import LinkAudience, TemporaryLink
from app.modules.access.domain.merge import RuleConflict
from app.modules.access.domain.rules import ANONYMOUS, AccessRule, Action, Effect, Scope, Subject
from tests.fakes import FakeAccessRuleRepository, FakeTemporaryLinkRepository, FakeUnitOfWork

NOW = datetime(2026, 11, 29, 12, 0, 0)
SURVIVOR, REMOVED, AUTHOR = uuid4(), uuid4(), uuid4()
CLIP, OTHER_CLIP, THIRD_CLIP, FOURTH_CLIP = (Scope.clip(uuid4()) for _ in range(4))


def rule(user, scope, effect=Effect.ALLOW, action=Action.VIEW) -> AccessRule:
    return AccessRule(Subject.user(user), effect, action, scope, created_by=AUTHOR, created_at=NOW)


def link(created_by) -> TemporaryLink:
    return TemporaryLink(
        clip_id=uuid4(), code_hash=str(uuid4()), code_prefix="abcdef", audience=LinkAudience.ANYONE,
        actions=frozenset({Action.VIEW}), expires_at=NOW + timedelta(days=1), created_by=created_by, created_at=NOW,
    )


class RecordingCache:
    def __init__(self) -> None:
        self.forgotten = 0

    def forget_all(self) -> None:
        self.forgotten += 1


@pytest.fixture
def rules():
    return FakeAccessRuleRepository(
        [
            rule(SURVIVOR, CLIP, Effect.ALLOW),
            rule(REMOVED, CLIP, Effect.BLOCK),  # conflict: the block wins
            rule(SURVIVOR, OTHER_CLIP, Effect.BLOCK),
            rule(REMOVED, OTHER_CLIP, Effect.ALLOW),  # conflict: the survivor's block stays
            rule(SURVIVOR, THIRD_CLIP, Effect.ALLOW),
            rule(REMOVED, THIRD_CLIP, Effect.ALLOW),  # a repeat
            rule(REMOVED, FOURTH_CLIP, Effect.ALLOW),  # only the removed one had it
            AccessRule(ANONYMOUS, Effect.BLOCK, Action.VIEW, FOURTH_CLIP, created_at=NOW),
        ]
    )


def _effects(rules, user):
    return {r.scope: r.effect for r in rules.of_subject(Subject.user(user))}


@pytest.mark.unit
def test_the_removed_accounts_rules_pass_to_the_survivor_and_the_block_wins(rules) -> None:
    links = FakeTemporaryLinkRepository([link(REMOVED), link(SURVIVOR), link(AUTHOR)])
    cache = RecordingCache()
    moved = rules.of_subject(Subject.user(REMOVED))[-1]

    conflicts = MergeAccessOfUser(rules, links, FakeUnitOfWork(), cache).execute(SURVIVOR, REMOVED)

    assert _effects(rules, SURVIVOR) == {
        CLIP: Effect.BLOCK, OTHER_CLIP: Effect.BLOCK, THIRD_CLIP: Effect.ALLOW, FOURTH_CLIP: Effect.ALLOW,
    }
    assert _effects(rules, REMOVED) == {}
    assert len(rules.all()) == 5  # four of the survivor and the anonymous one
    # A moved rule keeps its id, its author and its date.
    [kept] = [r for r in rules.of_subject(Subject.user(SURVIVOR)) if r.scope == FOURTH_CLIP]
    assert (kept.id, kept.created_by, kept.created_at) == (moved.id, AUTHOR, NOW)
    assert {(c.scope, c.survivor_effect, c.removed_effect) for c in conflicts} == {
        (CLIP, Effect.ALLOW, Effect.BLOCK), (OTHER_CLIP, Effect.BLOCK, Effect.ALLOW),
    }
    assert sorted(str(item.created_by) for item in links.links.values()) == sorted(map(str, [SURVIVOR, SURVIVOR, AUTHOR]))
    assert cache.forgotten == 1


@pytest.mark.unit
def test_repeating_the_order_changes_nothing_more(rules) -> None:
    merge = MergeAccessOfUser(rules, FakeTemporaryLinkRepository(), FakeUnitOfWork(), RecordingCache())
    merge.execute(SURVIVOR, REMOVED)
    before = dict(rules.rules)

    assert merge.execute(SURVIVOR, REMOVED) == []
    assert rules.rules == before
    assert merge.cache.forgotten == 1


@pytest.mark.unit
def test_the_comparator_sees_the_conflicts_without_changing_anything(rules) -> None:
    before = dict(rules.rules)

    conflicts = RuleConflictsOfMerge(rules).between(SURVIVOR, REMOVED)

    assert set(conflicts) == {
        RuleConflict(Action.VIEW, CLIP, Effect.ALLOW, Effect.BLOCK),
        RuleConflict(Action.VIEW, OTHER_CLIP, Effect.BLOCK, Effect.ALLOW),
    }
    assert rules.rules == before


class NamedTargets:
    """Only ``scope_name`` matters here: CLIP is called «Final»; the others are gone."""

    def scope_name(self, scope):
        return "Final" if scope == CLIP else None


@pytest.mark.unit
def test_the_comparator_describes_each_conflict_in_spanish_with_the_clip_name(rules) -> None:
    texts = RuleConflictsOfMerge(rules, NamedTargets()).describe(SURVIVOR, REMOVED)

    assert set(texts) == {
        "Ver en Vídeo «Final»: la cuenta que se queda permite y la otra bloquea; queda bloqueado.",
        "Ver en Vídeo borrado: la cuenta que se queda bloquea y la otra permite; queda bloqueado.",
    }
