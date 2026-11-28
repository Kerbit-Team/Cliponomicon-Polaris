import pytest

from app.modules.accounts.application.register import RegisterUser, RegisterUserCommand, RoleNotAllowedError
from app.modules.accounts.domain.sessions import RevokeReason
from app.modules.accounts.application.user_management import (
    ChangePassword,
    ChangePasswordCommand,
    CurrentPasswordRequiredError,
    DeleteUser,
    GetUser,
    InvalidCurrentPasswordError,
    ListUsers,
    PasswordNotChangeableError,
    UpdateUser,
    UpdateUserCommand,
    UsernameTakenError,
    UserNotFoundError,
    UserPermissionError,
    assignable_roles,
)
from app.modules.accounts.domain.user import AuthProvider, UserRole
from tests.factories import make_user
from tests.fakes import (
    FakeAuditLog,
    FakeClock,
    FakePasswordHasher,
    FakeSessionRepository,
    FakeUnitOfWork,
    FakeUserRepository,
)


@pytest.fixture
def world():
    root = make_user(username="root", role=UserRole.SUPER_ADMIN)
    boss = make_user(username="boss", role=UserRole.ADMIN)
    other_admin = make_user(username="other", role=UserRole.ADMIN)
    ana = make_user(username="ana", role=UserRole.USER, password_hash="hashed:old")
    sso = make_user(username="sso", role=UserRole.USER, auth_provider=AuthProvider.OIDC)
    users = FakeUserRepository([root, boss, other_admin, ana, sso])

    class World:
        pass

    w = World()
    w.root, w.boss, w.other_admin, w.ana, w.sso, w.users = root, boss, other_admin, ana, sso, users
    w.uow, w.audit, w.hasher = FakeUnitOfWork(), FakeAuditLog(), FakePasswordHasher()
    w.sessions, w.clock = FakeSessionRepository([root, boss, other_admin, ana, sso]), FakeClock()
    w.update = UpdateUser(users, w.uow, w.audit, w.sessions, w.clock)
    w.delete = DeleteUser(users, w.uow, w.audit)
    w.password = ChangePassword(users, w.hasher, w.uow, w.audit, w.sessions, w.clock)
    return w


@pytest.mark.unit
def test_list_users_shows_self_and_lower_ranks(world) -> None:
    names = lambda actor: {u.username for u in ListUsers(world.users).execute(actor)}  # noqa: E731

    assert names(world.root) == {"root", "boss", "other", "ana", "sso"}
    assert names(world.boss) == {"boss", "ana", "sso"}
    assert names(world.ana) == {"ana"}


@pytest.mark.unit
def test_get_user_refuses_same_or_higher_rank(world) -> None:
    assert GetUser(world.users).execute(world.boss, world.ana.id) is world.ana
    with pytest.raises(UserPermissionError, match="Not allowed to manage that user"):
        GetUser(world.users).execute(world.boss, world.other_admin.id)
    with pytest.raises(UserNotFoundError):
        GetUser(world.users).execute(world.boss, make_user().id)


@pytest.mark.unit
def test_assignable_roles_never_include_super_admin() -> None:
    assert set(assignable_roles(UserRole.SUPER_ADMIN)) == {UserRole.ADMIN, UserRole.USER}
    assert assignable_roles(UserRole.ADMIN) == [UserRole.USER]
    assert assignable_roles(UserRole.USER) == []


@pytest.mark.unit
def test_update_user_saves_and_audits_only_real_changes(world) -> None:
    updated = world.update.execute(
        world.root,
        UpdateUserCommand(world.ana.id, {"display_name": "Ana", "role": UserRole.ADMIN, "is_active": True}),
    )

    assert updated.role == UserRole.ADMIN and updated.display_name == "Ana"
    assert world.uow.commits == 1
    [entry] = world.audit.entries
    assert (entry.action, entry.entity_id, entry.actor_name) == ("user.update", str(world.ana.id), "root")
    assert entry.metadata == {
        "changes": {"display_name": {"before": None, "after": "Ana"}, "role": {"before": "user", "after": "admin"}}
    }


@pytest.mark.unit
def test_update_user_without_changes_is_not_audited(world) -> None:
    world.update.execute(world.boss, UpdateUserCommand(world.ana.id, {"is_active": True}))

    assert world.audit.entries == []


@pytest.mark.unit
@pytest.mark.parametrize(
    ("actor", "target", "changes", "message"),
    [
        ("boss", "boss", {"role": UserRole.USER}, "Not allowed to change your own role or active status"),
        ("boss", "boss", {"is_active": False}, "Not allowed to change your own role or active status"),
        ("root", "ana", {"role": UserRole.SUPER_ADMIN}, "Not allowed to assign super admin role"),
        ("boss", "ana", {"role": UserRole.ADMIN}, "Not allowed to assign that role"),
        ("boss", "other_admin", {"bio": "x"}, "Not allowed to manage that user"),
    ],
)
def test_update_user_rank_rules(world, actor, target, changes, message) -> None:
    with pytest.raises(UserPermissionError, match=message):
        world.update.execute(getattr(world, actor), UpdateUserCommand(getattr(world, target).id, changes))

    assert world.uow.commits == 0 and world.audit.entries == []


@pytest.mark.unit
def test_update_user_allows_own_username_and_refuses_one_taken(world) -> None:
    world.update.execute(world.ana, UpdateUserCommand(world.ana.id, {"username": "ana"}))
    world.update.execute(world.ana, UpdateUserCommand(world.ana.id, {"username": "anita"}))

    with pytest.raises(UsernameTakenError, match="Username already exists"):
        world.update.execute(world.ana, UpdateUserCommand(world.ana.id, {"username": "boss"}))


@pytest.mark.unit
def test_update_user_rejects_fields_that_are_not_editable(world) -> None:
    with pytest.raises(ValueError):
        world.update.execute(world.root, UpdateUserCommand(world.ana.id, {"password_hash": "x"}))


@pytest.mark.unit
def test_delete_user_is_audited_and_never_deletes_a_super_admin(world) -> None:
    world.delete.execute(world.boss, world.ana.id)

    assert world.users.get_by_id(world.ana.id) is None
    assert world.audit.entries[0].action == "user.delete"
    assert world.audit.entries[0].metadata == {"username": "ana", "role": "user"}
    with pytest.raises(UserPermissionError, match="Not allowed to delete a super admin"):
        world.delete.execute(world.root, world.root.id)


@pytest.mark.unit
def test_admin_sets_password_without_current_one_and_it_is_audited(world) -> None:
    world.password.execute(world.boss, ChangePasswordCommand(world.ana.id, new_password="new-secret"))

    assert world.ana.password_hash == "hashed:new-secret"
    [entry] = world.audit.entries
    assert entry.action == "user.password.set"
    assert "new-secret" not in str(entry.metadata)


@pytest.mark.unit
def test_own_password_needs_the_current_one_and_is_not_audited(world) -> None:
    with pytest.raises(CurrentPasswordRequiredError):
        world.password.execute(world.ana, ChangePasswordCommand(world.ana.id, new_password="n"))
    with pytest.raises(InvalidCurrentPasswordError):
        world.password.execute(world.ana, ChangePasswordCommand(world.ana.id, "n", current_password="wrong"))

    world.password.execute(world.ana, ChangePasswordCommand(world.ana.id, "n", current_password="old"))

    assert world.ana.password_hash == "hashed:n"
    assert world.audit.entries == []


@pytest.mark.unit
def test_oidc_accounts_keep_their_password_in_the_provider(world) -> None:
    with pytest.raises(PasswordNotChangeableError):
        world.password.execute(world.root, ChangePasswordCommand(world.sso.id, new_password="x"))


@pytest.mark.unit
def test_register_with_actor_checks_rank_and_audits(world) -> None:
    register = RegisterUser(world.users, world.hasher, world.uow, world.audit)

    with pytest.raises(RoleNotAllowedError):
        register.execute(RegisterUserCommand("eve", "secret", UserRole.ADMIN), actor=world.boss)
    created = register.execute(RegisterUserCommand("eve", "secret", UserRole.USER), actor=world.boss)

    assert world.audit.entries[0].action == "user.create"
    assert world.audit.entries[0].entity_id == str(created.id)
    assert world.audit.entries[0].metadata == {"username": "eve", "role": "user"}


# --- sessions closed on password change and deactivation (B-136) -----------------


def _open(world, user):
    from tests.fakes import fake_session_tokens

    return fake_session_tokens(world.sessions, world.clock).open(user, remember=False, user_agent=None).session


@pytest.mark.unit
def test_an_admin_setting_a_password_closes_every_session(world) -> None:
    first, second = _open(world, world.ana), _open(world, world.ana)

    world.password.execute(world.boss, ChangePasswordCommand(user_id=world.ana.id, new_password="new-secret-1",
                                                              keep_session_id=first.id))

    assert {s.revoked_reason for s in world.sessions.of(world.ana.id)} == {RevokeReason.PASSWORD_CHANGED}
    assert second.id != first.id


@pytest.mark.unit
def test_changing_your_own_password_keeps_the_current_session(world) -> None:
    current, other = _open(world, world.ana), _open(world, world.ana)

    world.password.execute(
        world.ana,
        ChangePasswordCommand(user_id=world.ana.id, new_password="new-secret-1", current_password="old",
                              keep_session_id=current.id),
    )

    sessions = {s.id: s.revoked_reason for s in world.sessions.of(world.ana.id)}
    assert sessions == {current.id: None, other.id: RevokeReason.PASSWORD_CHANGED}


@pytest.mark.unit
def test_deactivating_a_user_closes_its_sessions_and_other_edits_do_not(world) -> None:
    _open(world, world.ana)

    world.update.execute(world.boss, UpdateUserCommand(user_id=world.ana.id, changes={"bio": "hola"}))
    assert [s.revoked_at for s in world.sessions.of(world.ana.id)] == [None]
    world.update.execute(world.boss, UpdateUserCommand(user_id=world.ana.id, changes={"is_active": False}))

    assert [s.revoked_reason for s in world.sessions.of(world.ana.id)] == [RevokeReason.DEACTIVATED]
