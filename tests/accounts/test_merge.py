"""Merging a local account and an SSO one (B-082): the rules, the use case and the last step of the flow."""

from uuid import uuid4

import pytest

from app.modules.accounts.application.merge import DeleteRemovedAccount, MergeUsers, MergeUsersCommand
from app.modules.accounts.domain.events import UsersMerged
from app.modules.accounts.domain.merge import (
    MergeNotAllowedError,
    MergeRefusal,
    MergeSide,
    merged_username,
    plan_merge,
)
from app.modules.accounts.domain.sessions import RevokeReason
from app.modules.accounts.domain.user import OIDC_PASSWORD_HASH, AuthProvider, UserRole
from tests.factories import make_user
from tests.fakes import (
    FakeAuditLog,
    FakeClock,
    FakeOutbox,
    FakeSessionRepository,
    FakeUnitOfWork,
    FakeUserRepository,
    fake_session_tokens,
)


def local(**kwargs):
    return make_user(**{"username": "ana", "display_name": "Ana local", "bio": "bio local", **kwargs})


def sso(**kwargs):
    return make_user(
        **{
            "username": "ana.sso",
            "display_name": "Ana SSO",
            "auth_provider": AuthProvider.OIDC,
            "password_hash": OIDC_PASSWORD_HASH,
            "oidc_subject": "subject-ana",
            "oidc_email": "ana@example.com",
            "oidc_name": "Ana",
            "oidc_groups": ["clips"],
            **kwargs,
        }
    )


@pytest.fixture
def world():
    root = make_user(username="root", role=UserRole.SUPER_ADMIN)
    ana, ana_sso = local(avatar_image=b"local-avatar"), sso()
    users = FakeUserRepository([root, ana, ana_sso])

    class World:
        pass

    w = World()
    w.root, w.ana, w.sso, w.users = root, ana, ana_sso, users
    w.uow, w.audit, w.outbox, w.clock = FakeUnitOfWork(), FakeAuditLog(), FakeOutbox(), FakeClock()
    w.sessions = FakeSessionRepository([root, ana, ana_sso])
    w.merge = MergeUsers(users, w.sessions, w.uow, w.audit, w.outbox, w.clock)
    return w


def _open(world, user):
    return fake_session_tokens(world.sessions, world.clock).open(user, remember=False, user_agent=None).session


# --- The rules ------------------------------------------------------------------------------------


@pytest.mark.unit
def test_only_a_local_and_an_sso_account_merge_either_way_round() -> None:
    assert plan_merge(local(), sso(), {}, 1).survivor_takes_sso is True
    assert plan_merge(sso(), local(), {}, 1).survivor_takes_sso is False

    for survivor, removed in ((local(), local()), (sso(), sso(oidc_subject="other")), (local(), sso(oidc_subject=None))):
        with pytest.raises(MergeNotAllowedError) as refused:
            plan_merge(survivor, removed, {}, 1)
        assert refused.value.refusal == MergeRefusal.NOT_LOCAL_AND_SSO


@pytest.mark.unit
def test_an_account_does_not_merge_with_itself_or_while_blocked() -> None:
    ana = local()
    with pytest.raises(MergeNotAllowedError) as same:
        plan_merge(ana, ana, {}, 1)
    with pytest.raises(MergeNotAllowedError) as blocked:
        plan_merge(local(), sso(is_active=False), {}, 1)

    assert (same.value.refusal, blocked.value.refusal) == (MergeRefusal.SAME_ACCOUNT, MergeRefusal.INACTIVE)


@pytest.mark.unit
def test_each_field_comes_from_the_chosen_account_and_the_survivor_by_default() -> None:
    survivor, removed = local(role=UserRole.ADMIN), sso(bio=None)

    plan = plan_merge(
        survivor, removed, {"username": MergeSide.REMOVED, "bio": MergeSide.REMOVED, "role": MergeSide.SURVIVOR}, 1
    )

    assert plan.values == {
        "username": "ana.sso", "display_name": "Ana local", "bio": None, "avatar_image": None, "role": UserRole.ADMIN,
    }
    with pytest.raises(MergeNotAllowedError) as unknown:
        plan_merge(survivor, removed, {"password_hash": MergeSide.REMOVED}, 1)
    assert unknown.value.refusal == MergeRefusal.UNKNOWN_FIELD


@pytest.mark.unit
@pytest.mark.parametrize(
    ("survivor_role", "removed_role", "chosen", "super_admins", "allowed"),
    [
        # The only super admin is merged away and the result is not one: refused.
        (UserRole.USER, UserRole.SUPER_ADMIN, MergeSide.SURVIVOR, 1, False),
        # The result keeps the role: fine.
        (UserRole.USER, UserRole.SUPER_ADMIN, MergeSide.REMOVED, 1, True),
        # Another super admin remains: fine.
        (UserRole.USER, UserRole.SUPER_ADMIN, MergeSide.SURVIVOR, 2, True),
        # Two super admins become one.
        (UserRole.SUPER_ADMIN, UserRole.SUPER_ADMIN, MergeSide.SURVIVOR, 2, True),
    ],
)
def test_the_instance_keeps_a_super_admin(survivor_role, removed_role, chosen, super_admins, allowed) -> None:
    def run():
        return plan_merge(local(role=survivor_role), sso(role=removed_role), {"role": chosen}, super_admins)

    if allowed:
        run()
    else:
        with pytest.raises(MergeNotAllowedError) as refused:
            run()
        assert refused.value.refusal == MergeRefusal.NO_SUPER_ADMIN_LEFT


# --- The use case ---------------------------------------------------------------------------------


@pytest.mark.unit
def test_merging_blocks_the_removed_account_and_gives_the_survivor_the_sso_identity(world) -> None:
    result = world.merge.execute(
        world.root,
        MergeUsersCommand(world.ana.id, world.sso.id, {"username": MergeSide.REMOVED, "avatar_image": MergeSide.SURVIVOR}),
    )

    survivor, removed = world.users.get_by_id(world.ana.id), world.users.get_by_id(world.sso.id)
    assert result.survivor is survivor and result.closed_own_session is False
    # The survivor keeps its UUID, takes the chosen values and only signs in through SSO.
    assert (survivor.username, survivor.display_name, survivor.avatar_image) == ("ana.sso", "Ana local", b"local-avatar")
    assert (survivor.auth_provider, survivor.password_hash) == (AuthProvider.OIDC, OIDC_PASSWORD_HASH)
    assert (survivor.oidc_subject, survivor.oidc_email, survivor.oidc_groups) == ("subject-ana", "ana@example.com", ["clips"])
    # The removed one waits, blocked and renamed, for the last step of the flow.
    assert (removed.username, removed.is_active, removed.oidc_subject) == (merged_username(world.sso.id), False, None)
    assert world.users.deleted == []
    assert world.uow.commits == 1


@pytest.mark.unit
def test_an_sso_survivor_keeps_its_identity(world) -> None:
    world.merge.execute(world.root, MergeUsersCommand(world.sso.id, world.ana.id, {"bio": MergeSide.REMOVED}))

    survivor = world.users.get_by_id(world.sso.id)
    assert (survivor.username, survivor.bio, survivor.oidc_subject) == ("ana.sso", "bio local", "subject-ana")
    assert world.users.get_by_id(world.ana.id).username == merged_username(world.ana.id)


@pytest.mark.unit
def test_merging_closes_the_sessions_of_both_accounts_and_tells_the_actor_about_its_own(world) -> None:
    _open(world, world.ana), _open(world, world.sso), _open(world, world.root)
    world.users.update(world.ana.id, role=UserRole.SUPER_ADMIN.value)

    result = world.merge.execute(world.ana, MergeUsersCommand(world.ana.id, world.sso.id))

    assert result.closed_own_session is True
    assert {s.revoked_reason for s in world.sessions.of(world.ana.id)} == {RevokeReason.MERGED}
    assert {s.revoked_reason for s in world.sessions.of(world.sso.id)} == {RevokeReason.MERGED}
    assert {s.revoked_reason for s in world.sessions.of(world.root.id)} == {None}


@pytest.mark.unit
def test_merging_is_audited_and_announced(world) -> None:
    world.merge.execute(world.root, MergeUsersCommand(world.ana.id, world.sso.id, {"role": MergeSide.REMOVED}))

    [entry] = world.audit.entries
    assert (entry.action, entry.entity_id, entry.actor_name) == ("user.merge", str(world.ana.id), "root")
    assert entry.metadata["removed_id"] == str(world.sso.id)
    assert entry.metadata["usernames"] == {"survivor": "ana", "removed": "ana.sso"}
    assert entry.metadata["choices"] == {"role": "removed"}
    assert world.outbox.messages == [UsersMerged(survivor_id=world.ana.id, removed_id=world.sso.id)]


@pytest.mark.unit
def test_only_a_super_admin_merges_and_a_refusal_changes_nothing(world) -> None:
    boss = world.users.add(make_user(username="boss", role=UserRole.ADMIN))
    with pytest.raises(MergeNotAllowedError) as not_root:
        world.merge.execute(boss, MergeUsersCommand(world.ana.id, world.sso.id))
    with pytest.raises(MergeNotAllowedError) as missing:
        world.merge.execute(world.root, MergeUsersCommand(world.ana.id, uuid4()))
    with pytest.raises(MergeNotAllowedError) as two_locals:
        world.merge.execute(world.root, MergeUsersCommand(world.ana.id, boss.id))

    assert [e.value.refusal for e in (not_root, missing, two_locals)] == [
        MergeRefusal.NOT_SUPER_ADMIN, MergeRefusal.NOT_FOUND, MergeRefusal.NOT_LOCAL_AND_SSO,
    ]
    assert world.users.updated == [] and world.outbox.messages == [] and world.uow.commits == 0


# --- The last step of the flow --------------------------------------------------------------------


@pytest.mark.unit
def test_the_last_step_deletes_the_removed_account_once(world) -> None:
    world.merge.execute(world.root, MergeUsersCommand(world.ana.id, world.sso.id))
    delete = DeleteRemovedAccount(world.users, FakeUnitOfWork())

    assert delete.execute(world.sso.id) is True
    assert delete.execute(world.sso.id) is False  # a repeated order does nothing
    assert world.users.deleted == [world.sso.id]


@pytest.mark.unit
def test_the_last_step_leaves_an_account_someone_changed_after_the_merge(world) -> None:
    delete = DeleteRemovedAccount(world.users, FakeUnitOfWork())
    world.merge.execute(world.root, MergeUsersCommand(world.ana.id, world.sso.id))
    world.users.update(world.sso.id, is_active=True)

    assert delete.execute(world.sso.id) is False
    assert delete.execute(world.ana.id) is False  # never an account that was not removed
    assert world.users.deleted == []
