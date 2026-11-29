from uuid import uuid4

import pytest

from app.modules.access.application.rules import (
    AccessPermissionError,
    CheckAccess,
    DeleteClipRules,
    DuplicateRuleError,
    ManageRules,
    MissingClipError,
    RuleNotFoundError,
)
from app.modules.access.domain.rules import ANONYMOUS, INSTANCE, REGISTERED, Action, ClipFacts, Effect, Scope
from app.shared.domain.actor import Actor, Role
from tests.fakes import FakeAccessRuleRepository, FakeAuditLog, FakeClock, FakeUnitOfWork, FakeUserDirectory

owner = Actor(id=uuid4(), role=Role.USER, name="owner")
other = Actor(id=uuid4(), role=Role.USER, name="other")
admin = Actor(id=uuid4(), role=Role.ADMIN, name="admin")
clip = ClipFacts(id=uuid4(), owner_id=owner.id)
CLIP = Scope.clip(clip.id)


@pytest.fixture
def world():
    rules, uow, audit = FakeAccessRuleRepository(), FakeUnitOfWork(), FakeAuditLog()
    return rules, uow, audit, ManageRules(rules, uow, audit, FakeClock(), FakeUserDirectory())


@pytest.mark.unit
def test_the_owner_manages_its_clip_without_audit(world) -> None:
    rules, uow, audit, manage = world

    added = manage.add(owner, ANONYMOUS, Effect.BLOCK, Action.VIEW, CLIP, clip)

    assert manage.list(owner, CLIP, clip) == [added] and added.created_by == owner.id
    manage.remove(owner, added.id, clip)
    assert rules.rules == {} and uow.commits == 2 and audit.entries == []


@pytest.mark.unit
def test_an_admin_on_someone_elses_clip_or_on_the_catalog_is_audited(world) -> None:
    rules, uow, audit, manage = world
    category = Scope.category(uuid4())

    on_clip = manage.add(admin, REGISTERED, Effect.BLOCK, Action.DOWNLOAD, CLIP, clip)
    on_category = manage.add(admin, ANONYMOUS, Effect.BLOCK, Action.VIEW, category)
    manage.remove(admin, on_category.id)

    assert [entry.action for entry in audit.entries] == ["access.rule.create", "access.rule.create", "access.rule.delete"]
    assert audit.entries[0].entity_id == str(on_clip.id)
    assert audit.entries[1].metadata == {
        "subject": "anonymous", "user_id": None, "effect": "block", "action": "view",
        "scope": "category", "scope_id": str(category.id),
    }


@pytest.mark.unit
@pytest.mark.parametrize("scope", [INSTANCE, Scope.category(uuid4()), Scope.tag(uuid4())])
def test_only_admins_manage_instance_category_and_tag(world, scope) -> None:
    _, _, _, manage = world

    with pytest.raises(AccessPermissionError):
        manage.add(owner, ANONYMOUS, Effect.BLOCK, Action.VIEW, scope)
    with pytest.raises(AccessPermissionError):
        manage.list(owner, scope)


@pytest.mark.unit
def test_another_user_cannot_touch_the_rules_of_a_clip(world) -> None:
    rules, _, _, manage = world
    existing = manage.add(owner, ANONYMOUS, Effect.BLOCK, Action.VIEW, CLIP, clip)

    with pytest.raises(AccessPermissionError):
        manage.add(other, ANONYMOUS, Effect.ALLOW, Action.EMBED, CLIP, clip)
    with pytest.raises(AccessPermissionError):
        manage.remove(other, existing.id, clip)
    assert list(rules.rules) == [existing.id]


@pytest.mark.unit
def test_a_clip_scope_needs_its_clip_and_a_rule_is_looked_up_through_its_own_clip(world) -> None:
    _, _, _, manage = world
    existing = manage.add(owner, ANONYMOUS, Effect.BLOCK, Action.VIEW, CLIP, clip)
    mine_too = ClipFacts(id=uuid4(), owner_id=owner.id)

    with pytest.raises(MissingClipError):
        manage.add(owner, ANONYMOUS, Effect.BLOCK, Action.VIEW, CLIP)
    with pytest.raises(MissingClipError):
        manage.add(owner, ANONYMOUS, Effect.BLOCK, Action.VIEW, CLIP, mine_too)
    with pytest.raises(RuleNotFoundError):
        manage.remove(owner, existing.id, mine_too)
    with pytest.raises(RuleNotFoundError):
        manage.remove(owner, uuid4(), clip)


@pytest.mark.unit
def test_one_rule_per_subject_action_and_scope(world) -> None:
    _, _, _, manage = world
    manage.add(owner, ANONYMOUS, Effect.BLOCK, Action.VIEW, CLIP, clip)

    with pytest.raises(DuplicateRuleError):
        manage.add(owner, ANONYMOUS, Effect.ALLOW, Action.VIEW, CLIP, clip)
    manage.add(owner, ANONYMOUS, Effect.ALLOW, Action.DOWNLOAD, CLIP, clip)  # another action is another rule


@pytest.mark.unit
def test_check_access_reads_the_stored_rules(world) -> None:
    rules, _, _, manage = world
    manage.add(owner, ANONYMOUS, Effect.BLOCK, Action.VIEW, CLIP, clip)
    check = CheckAccess(rules)

    assert not check.can(None, Action.VIEW, clip) and check.can(other, Action.VIEW, clip)
    assert not check.view_filter(None).admits(clip) and check.view_filter(other).admits(clip)


@pytest.mark.unit
def test_deleting_a_clip_forgets_its_rules_and_repeating_it_is_harmless(world) -> None:
    rules, uow, _, manage = world
    manage.add(owner, ANONYMOUS, Effect.BLOCK, Action.VIEW, CLIP, clip)
    kept = manage.add(admin, ANONYMOUS, Effect.BLOCK, Action.VIEW, INSTANCE)
    delete = DeleteClipRules(rules, uow)

    assert delete.execute(clip.id) == 1
    assert delete.execute(clip.id) == 0
    assert list(rules.rules) == [kept.id]
