"""The precedence of decision 27 and the answers of the ACL plan (docs/plans/archive/2026-11-28-acl.md)."""

import itertools
import random
from uuid import uuid4

import pytest

from app.modules.access.domain.rules import (
    ANONYMOUS,
    INSTANCE,
    REGISTERED,
    AccessRule,
    Action,
    ClipFacts,
    Effect,
    InvalidRuleError,
    Scope,
    Subject,
    decide,
    view_filter,
)
from app.shared.domain.actor import Actor, Role

ALLOW, BLOCK = Effect.ALLOW, Effect.BLOCK
VIEW = Action.VIEW

ana = Actor(id=uuid4(), role=Role.USER, name="ana")
bob = Actor(id=uuid4(), role=Role.USER, name="bob")
owner = Actor(id=uuid4(), role=Role.USER, name="owner")
admin = Actor(id=uuid4(), role=Role.ADMIN, name="admin")
terror, comedy, tag = Scope.category(uuid4()), Scope.category(uuid4()), Scope.tag(uuid4())
clip = ClipFacts(id=uuid4(), owner_id=owner.id, category_ids=frozenset({terror.id}), tag_ids=frozenset({tag.id}))
CLIP = Scope.clip(clip.id)


def rule(subject, effect, scope, action=VIEW) -> AccessRule:
    return AccessRule(subject=subject, effect=effect, action=action, scope=scope)


def can(rules, actor, action=VIEW, target=clip) -> bool:
    return decide(rules, actor, action, target)


@pytest.mark.unit
def test_without_rules_everything_is_allowed_to_everyone() -> None:
    for actor, action in itertools.product((None, ana), Action):
        assert can([], actor, action)


@pytest.mark.unit
@pytest.mark.parametrize("actor", [owner, admin])
def test_owner_and_admins_may_do_everything(actor) -> None:
    rules = [rule(REGISTERED, BLOCK, scope, action) for scope in (CLIP, terror, INSTANCE) for action in Action]
    rules += [rule(Subject.user(actor.id), BLOCK, CLIP, action) for action in Action]

    assert all(can(rules, actor, action) for action in Action)


@pytest.mark.unit
def test_anonymous_and_registered_rules_touch_only_their_side() -> None:
    rules = [rule(ANONYMOUS, BLOCK, CLIP)]

    assert not can(rules, None)
    assert can(rules, ana)
    assert not can([rule(REGISTERED, BLOCK, CLIP)], ana) and can([rule(REGISTERED, BLOCK, CLIP)], None)


@pytest.mark.unit
def test_the_instance_is_the_default_the_clip_can_change() -> None:
    # Plan answer: the most concrete scope wins (clip > category or tag > instance).
    rules = [rule(ANONYMOUS, BLOCK, INSTANCE), rule(ANONYMOUS, ALLOW, CLIP)]
    other = ClipFacts(id=uuid4(), owner_id=owner.id)

    assert can(rules, None)
    assert not can(rules, None, target=other)


@pytest.mark.unit
def test_the_clip_wins_over_its_category_and_the_category_over_the_instance() -> None:
    assert can([rule(REGISTERED, BLOCK, terror), rule(REGISTERED, ALLOW, CLIP)], ana)
    assert not can([rule(REGISTERED, ALLOW, terror), rule(REGISTERED, BLOCK, CLIP)], ana)
    assert can([rule(REGISTERED, BLOCK, INSTANCE), rule(REGISTERED, ALLOW, terror)], ana)


@pytest.mark.unit
def test_between_a_category_and_a_tag_the_block_wins() -> None:
    assert not can([rule(REGISTERED, ALLOW, terror), rule(REGISTERED, BLOCK, tag)], ana)
    assert not can([rule(REGISTERED, BLOCK, terror), rule(REGISTERED, ALLOW, tag)], ana)


@pytest.mark.unit
def test_in_one_scope_the_named_user_wins_over_the_group() -> None:
    # Plan example: «Terror» blocks the registered users and allows Ana.
    rules = [rule(REGISTERED, BLOCK, terror), rule(Subject.user(ana.id), ALLOW, terror)]

    assert can(rules, ana)
    assert not can(rules, bob)


@pytest.mark.unit
def test_the_scope_is_looked_at_before_the_subject() -> None:
    # Plan example: the instance names Ana and blocks her; the clip lets the registered users in.
    rules = [rule(Subject.user(ana.id), BLOCK, INSTANCE), rule(REGISTERED, ALLOW, CLIP)]

    assert can(rules, ana)


@pytest.mark.unit
def test_without_view_no_other_action_is_allowed() -> None:
    rules = [rule(REGISTERED, BLOCK, CLIP)] + [rule(REGISTERED, ALLOW, CLIP, action) for action in Action if action != VIEW]

    assert not any(can(rules, ana, action) for action in Action)


@pytest.mark.unit
def test_each_action_has_its_own_rules() -> None:
    rules = [rule(ANONYMOUS, BLOCK, INSTANCE, Action.DOWNLOAD), rule(ANONYMOUS, BLOCK, terror, Action.EMBED)]

    assert can(rules, None, VIEW) and can(rules, None, Action.INTERACT)
    assert not can(rules, None, Action.DOWNLOAD) and not can(rules, None, Action.EMBED)


@pytest.mark.unit
def test_rules_of_other_clips_categories_or_users_are_ignored() -> None:
    rules = [rule(REGISTERED, BLOCK, comedy), rule(REGISTERED, BLOCK, Scope.clip(uuid4())), rule(Subject.user(bob.id), BLOCK, CLIP)]

    assert can(rules, ana)


@pytest.mark.unit
def test_subjects_and_scopes_check_their_ids() -> None:
    with pytest.raises(InvalidRuleError):
        Subject(Subject.user(ana.id).type)
    with pytest.raises(InvalidRuleError):
        Scope(INSTANCE.type, uuid4())
    with pytest.raises(InvalidRuleError):
        Scope(terror.type)


# --- the listing filter gives the same answer as decide ------------------------------


def _universe():
    """Clips with every mix of none, one or both of two categories and two tags."""
    categories = [Scope.category(uuid4()) for _ in range(2)]
    tags = [Scope.tag(uuid4()) for _ in range(2)]
    mixes = [(), (0,), (1,), (0, 1)]
    clips = [
        ClipFacts(
            id=uuid4(),
            owner_id=owner.id,
            category_ids=frozenset(categories[i].id for i in cats),
            tag_ids=frozenset(tags[i].id for i in tgs),
        )
        for cats, tgs in itertools.product(mixes, mixes)
    ]
    scopes = [INSTANCE, *categories, *tags, *(Scope.clip(c.id) for c in clips[:4])]
    subjects = [ANONYMOUS, REGISTERED, Subject.user(ana.id), Subject.user(bob.id)]
    return clips, scopes, subjects


@pytest.mark.unit
def test_the_listing_filter_agrees_with_decide_on_random_rule_sets() -> None:
    clips, scopes, subjects = _universe()
    keys = list(itertools.product(subjects, scopes))
    generator = random.Random(27)
    actors = (None, ana, bob, owner, admin)
    for _ in range(400):
        chosen = generator.sample(keys, generator.randint(0, 8))
        rules = [rule(subject, generator.choice((ALLOW, BLOCK)), scope) for subject, scope in chosen]
        for actor in actors:
            listing = view_filter(rules, actor)
            for target in clips:
                assert listing.admits(target) == can(rules, actor, VIEW, target), (rules, actor, target)


@pytest.mark.unit
def test_the_listing_filter_ignores_other_actions() -> None:
    listing = view_filter([rule(ANONYMOUS, BLOCK, INSTANCE, Action.DOWNLOAD)], None)

    assert listing.admits(clip)
