"""The backoffice side of the rules (B-068, phase C)."""

from uuid import uuid4

import pytest

from app.modules.access.public import ANONYMOUS, AccessPermissionError, AccessRule, Action, Effect, NewRule, Scope
from app.modules.access.public import ScopeType, SubjectType
from app.shared.domain.actor import Actor, Role
from tests.fakes import FakeAccessRuleRepository, FakeAuditLog, rules_console

admin = Actor(id=uuid4(), role=Role.ADMIN, name="boss")
user = Actor(id=uuid4(), role=Role.USER, name="ana")


@pytest.mark.unit
def test_only_admins_use_it() -> None:
    console = rules_console()
    new = NewRule(SubjectType.ANONYMOUS, Effect.BLOCK, Action.VIEW, ScopeType.INSTANCE)

    for call in (lambda: console.list(user), lambda: console.add(user, new), lambda: console.remove(user, uuid4())):
        with pytest.raises(AccessPermissionError):
            call()


@pytest.mark.unit
def test_a_rule_of_a_deleted_clip_can_still_be_removed_and_is_audited() -> None:
    store, audit = FakeAccessRuleRepository(), FakeAuditLog()
    rule = store.add(AccessRule(ANONYMOUS, Effect.BLOCK, Action.VIEW, Scope.clip(uuid4())))
    console = rules_console(store, audit=audit)

    [view] = console.list(admin)
    console.remove(admin, rule.id)

    assert view.scope_name is None and store.rules == {}
    assert [entry.action for entry in audit.entries] == ["access.rule.delete"]
