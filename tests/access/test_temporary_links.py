"""Temporary links (B-069, decision 28): the link itself and who creates, lists and revokes them."""

from datetime import datetime, timedelta
from uuid import uuid4

import pytest

from app.modules.access.application.links import LinkDurationError, LinkLimits, LinkNotFoundError, ManageLinks, NewLink
from app.modules.access.application.rules import AccessPermissionError, DeleteClipRules
from app.modules.access.domain.links import (
    InvalidLinkError,
    LinkAudience,
    LinkStatus,
    TemporaryLink,
    hash_code,
    new_code,
)
from app.modules.access.domain.rules import Action, ClipFacts
from app.shared.domain.actor import Actor, Role
from tests.fakes import (
    FakeAccessRuleRepository,
    FakeAuditLog,
    FakeClock,
    FakeTemporaryLinkRepository,
    FakeUnitOfWork,
)

owner = Actor(id=uuid4(), role=Role.USER, name="owner")
other = Actor(id=uuid4(), role=Role.USER, name="other")
admin = Actor(id=uuid4(), role=Role.ADMIN, name="admin")
clip = ClipFacts(id=uuid4(), owner_id=owner.id)
NOW = datetime(2026, 11, 29, 12, 0, 0)
VIEW_ONLY = frozenset({Action.VIEW})
EVERYTHING = frozenset(Action)


def link(audience=LinkAudience.ANYONE, actions=EVERYTHING, **changes) -> TemporaryLink:
    values = dict(
        clip_id=clip.id, code_hash="h", code_prefix="abcdef", audience=audience, actions=actions,
        expires_at=NOW + timedelta(days=1), created_by=owner.id, created_at=NOW,
    )
    return TemporaryLink(**(values | changes))


@pytest.mark.unit
def test_a_code_is_22_url_safe_characters_and_only_its_hash_is_kept() -> None:
    code = new_code()

    assert len(code) == 22 and code.replace("-", "").replace("_", "").isalnum()
    assert new_code() != code
    assert hash_code(code) == hash_code(code) != code and len(hash_code(code)) == 64


@pytest.mark.unit
def test_a_link_needs_view() -> None:
    with pytest.raises(InvalidLinkError):
        link(actions=frozenset({Action.DOWNLOAD}))


@pytest.mark.unit
def test_status_and_what_a_link_admits() -> None:
    anyone, registered = link(), link(audience=LinkAudience.REGISTERED, actions=VIEW_ONLY)

    assert anyone.status(NOW) == LinkStatus.ACTIVE
    assert anyone.admits(None, Action.VIEW, NOW) and anyone.admits(None, Action.EMBED, NOW)
    assert not anyone.admits(None, Action.INTERACT, NOW)  # interacting always needs a session
    assert anyone.admits(other, Action.INTERACT, NOW)
    assert not registered.admits(None, Action.VIEW, NOW)
    assert registered.admits(other, Action.VIEW, NOW) and not registered.admits(other, Action.DOWNLOAD, NOW)


@pytest.mark.unit
def test_an_expired_or_revoked_link_admits_nothing() -> None:
    expired, revoked = link(), link(revoked_at=NOW)

    assert expired.status(NOW + timedelta(days=1)) == LinkStatus.EXPIRED
    assert not expired.admits(other, Action.VIEW, NOW + timedelta(days=1))
    assert revoked.status(NOW) == LinkStatus.REVOKED and not revoked.admits(other, Action.VIEW, NOW)


@pytest.fixture
def world():
    links, uow, audit, clock = FakeTemporaryLinkRepository(), FakeUnitOfWork(), FakeAuditLog(), FakeClock(NOW)
    limits = LinkLimits(default_days=7, max_days=30)
    manage = ManageLinks(links, uow, audit, clock, lambda: limits)
    return links, uow, audit, clock, manage


@pytest.mark.unit
def test_the_owner_creates_a_link_and_gets_its_code_once(world) -> None:
    links, uow, audit, _, manage = world

    created = manage.create(owner, clip, NewLink(LinkAudience.ANYONE, VIEW_ONLY))

    stored = links.get(created.id)
    assert created.code and stored.code is None  # the code is not stored, only its hash
    assert stored.code_hash == hash_code(created.code) and stored.code_prefix == created.code[:6]
    assert stored.expires_at == NOW + timedelta(days=7)  # the default of «Configuración»
    assert (stored.created_by, stored.uses, uow.commits, audit.entries) == (owner.id, 0, 1, [])


@pytest.mark.unit
@pytest.mark.parametrize("hours", [0, 30 * 24 + 1])
def test_a_duration_outside_one_hour_and_the_maximum_is_refused(world, hours) -> None:
    links, _, _, _, manage = world

    with pytest.raises(LinkDurationError):
        manage.create(owner, clip, NewLink(LinkAudience.ANYONE, VIEW_ONLY, expires_in_hours=hours))
    assert links.links == {}


@pytest.mark.unit
def test_a_default_over_the_maximum_uses_the_maximum() -> None:
    links = FakeTemporaryLinkRepository()
    manage = ManageLinks(links, FakeUnitOfWork(), FakeAuditLog(), FakeClock(NOW), lambda: LinkLimits(10, 2))

    created = manage.create(owner, clip, NewLink(LinkAudience.ANYONE, VIEW_ONLY))

    assert created.expires_at == NOW + timedelta(days=2)


@pytest.mark.unit
def test_only_the_owner_and_the_admins_handle_the_links_of_a_clip(world) -> None:
    _, _, audit, _, manage = world
    created = manage.create(admin, clip, NewLink(LinkAudience.REGISTERED, EVERYTHING, expires_in_hours=1))

    for action in (
        lambda: manage.create(other, clip, NewLink(LinkAudience.ANYONE, VIEW_ONLY)),
        lambda: manage.of_clip(other, clip),
        lambda: manage.revoke(other, clip, created.id),
    ):
        with pytest.raises(AccessPermissionError):
            action()
    manage.revoke(admin, clip, created.id)
    # An admin on someone else's clip is audited, as with the rules.
    assert [entry.action for entry in audit.entries] == ["access.link.create", "access.link.revoke"]
    assert audit.entries[0].entity_type == "temporary_link" and "code" not in str(audit.entries[0].metadata)


@pytest.mark.unit
def test_revoking_keeps_the_link_marked_and_a_second_revoke_keeps_the_first_date(world) -> None:
    links, uow, _, clock, manage = world
    created = manage.create(owner, clip, NewLink(LinkAudience.ANYONE, VIEW_ONLY))

    manage.revoke(owner, clip, created.id)
    clock.advance(hours=1)
    manage.revoke(owner, clip, created.id)

    assert links.get(created.id).revoked_at == NOW and uow.commits == 2
    assert manage.of_clip(owner, clip)[0].status(clock()) == LinkStatus.REVOKED


@pytest.mark.unit
def test_a_link_is_not_revoked_through_another_clip(world) -> None:
    _, _, _, _, manage = world
    created = manage.create(owner, clip, NewLink(LinkAudience.ANYONE, VIEW_ONLY))
    another = ClipFacts(id=uuid4(), owner_id=owner.id)

    with pytest.raises(LinkNotFoundError):
        manage.revoke(owner, another, created.id)
    with pytest.raises(LinkNotFoundError):
        manage.revoke(owner, clip, uuid4())


@pytest.mark.unit
def test_my_links_are_the_ones_i_created_newest_first_in_pages(world) -> None:
    _, _, _, clock, manage = world
    first = manage.create(owner, clip, NewLink(LinkAudience.ANYONE, VIEW_ONLY))
    clock.advance(minutes=1)
    second = manage.create(owner, clip, NewLink(LinkAudience.ANYONE, VIEW_ONLY))
    manage.create(admin, clip, NewLink(LinkAudience.ANYONE, VIEW_ONLY))

    page, total = manage.mine(owner, limit=1, offset=0)

    assert total == 2 and [item.id for item in page] == [second.id]
    assert [item.id for item in manage.mine(owner, limit=1, offset=1)[0]] == [first.id]


@pytest.mark.unit
def test_deleting_a_clip_deletes_its_links_too(world) -> None:
    links, _, _, _, manage = world
    manage.create(owner, clip, NewLink(LinkAudience.ANYONE, VIEW_ONLY))
    kept = manage.create(owner, ClipFacts(id=uuid4(), owner_id=owner.id), NewLink(LinkAudience.ANYONE, VIEW_ONLY))

    DeleteClipRules(FakeAccessRuleRepository(), FakeUnitOfWork(), None, links).execute(clip.id)

    assert list(links.links) == [kept.id]


@pytest.mark.unit
def test_a_grant_answers_only_for_its_clip_and_its_actions() -> None:
    from app.modules.access.application.links import LinkGrant

    grant = LinkGrant(link(actions=frozenset({Action.VIEW, Action.DOWNLOAD})), NOW)
    another = ClipFacts(id=uuid4(), owner_id=owner.id)

    assert grant.clip_id == clip.id
    assert grant.can(None, Action.VIEW, clip) and grant.can(None, Action.DOWNLOAD, clip)
    assert not grant.can(None, Action.EMBED, clip) and not grant.can(None, Action.VIEW, another)
    nothing = LinkGrant(None, NOW)
    assert nothing.clip_id is None and not nothing.can(admin, Action.VIEW, clip)


@pytest.mark.unit
def test_opening_finds_only_active_links_and_counts_uses() -> None:
    from app.modules.access.application.links import OpenLinks

    links, uow, clock = FakeTemporaryLinkRepository(), FakeUnitOfWork(), FakeClock(NOW)
    active = links.add(link(code_hash=hash_code("good")))
    links.add(link(code_hash=hash_code("gone"), revoked_at=NOW))
    links.add(link(code_hash=hash_code("old"), expires_at=NOW))
    opener = OpenLinks(links, uow, clock)

    assert opener.grant("good").link.id == active.id
    for code in ("gone", "old", "unknown", "x" * 65):
        assert opener.grant(code).link is None, code

    opener.record_use(opener.grant("good"))
    opener.record_use(opener.grant("unknown"))  # nothing to count
    assert (links.get(active.id).uses, links.get(active.id).last_used_at, uow.commits) == (1, NOW, 1)


@pytest.mark.unit
def test_the_purge_forgets_links_revoked_or_expired_long_ago() -> None:
    from app.modules.access.application.links import PurgeOldLinks

    links, uow = FakeTemporaryLinkRepository(), FakeUnitOfWork()
    month = timedelta(days=30)
    kept = [
        links.add(link()),  # active
        links.add(link(revoked_at=NOW - month + timedelta(hours=1))),
        links.add(link(expires_at=NOW - month + timedelta(hours=1))),
    ]
    links.add(link(revoked_at=NOW - month - timedelta(hours=1)))
    links.add(link(expires_at=NOW - month - timedelta(hours=1)))

    assert PurgeOldLinks(links, uow, FakeClock(NOW), retention_days=30).execute() == 2
    assert set(links.links) == {item.id for item in kept} and uow.commits == 1
