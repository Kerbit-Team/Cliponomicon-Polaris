"""The temporary_links table (B-069): round trip, the unique hash, pages and the clip cleanup."""

from dataclasses import replace
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.modules.access.domain.links import LinkAudience, TemporaryLink
from app.modules.access.domain.rules import Action
from app.modules.access.infrastructure.link_repository import SqlAlchemyTemporaryLinkRepository

NOW = datetime(2026, 11, 29, 12, 0, 0)


def link(clip_id, created_by, code_hash=None, minutes=0) -> TemporaryLink:
    return TemporaryLink(
        clip_id=clip_id, code_hash=code_hash or uuid4().hex, code_prefix="abcdef", audience=LinkAudience.REGISTERED,
        actions=frozenset({Action.VIEW, Action.DOWNLOAD}), expires_at=NOW + timedelta(days=7),
        created_by=created_by, created_at=NOW + timedelta(minutes=minutes),
    )


@pytest.mark.db
def test_a_link_round_trips_and_its_revocation_and_uses_are_saved(session_factory) -> None:
    clip, ana = uuid4(), uuid4()
    with session_factory() as db:
        stored = SqlAlchemyTemporaryLinkRepository(db).add(link(clip, ana))
        db.commit()

    with session_factory() as db:
        repository = SqlAlchemyTemporaryLinkRepository(db)
        assert repository.get(stored.id) == stored
        repository.save(replace(stored, revoked_at=NOW, uses=3, last_used_at=NOW))
        db.commit()

    with session_factory() as db:
        saved = SqlAlchemyTemporaryLinkRepository(db).get(stored.id)
        assert (saved.revoked_at, saved.uses, saved.last_used_at) == (NOW, 3, NOW)
        assert saved.actions == frozenset({Action.VIEW, Action.DOWNLOAD})


@pytest.mark.db
def test_two_links_never_share_a_code_hash(session_factory) -> None:
    with session_factory() as db:
        repository = SqlAlchemyTemporaryLinkRepository(db)
        repository.add(link(uuid4(), uuid4(), code_hash="same"))
        with pytest.raises(IntegrityError):
            repository.add(link(uuid4(), uuid4(), code_hash="same"))


@pytest.mark.db
def test_links_of_a_clip_and_of_a_creator_newest_first_and_the_clip_cleanup(session_factory) -> None:
    clip, other_clip, ana, bea = uuid4(), uuid4(), uuid4(), uuid4()
    with session_factory() as db:
        repository = SqlAlchemyTemporaryLinkRepository(db)
        old = repository.add(link(clip, ana))
        new = repository.add(link(clip, ana, minutes=5))
        elsewhere = repository.add(link(other_clip, bea))
        db.commit()

        assert [item.id for item in repository.of_clip(clip)] == [new.id, old.id]
        page, total = repository.of_creator(ana, limit=1, offset=1)
        assert total == 2 and [item.id for item in page] == [old.id]

        assert repository.remove_of_clip(clip) == 2
        db.commit()
        assert repository.remove_of_clip(clip) == 0
        assert [item.id for item in repository.of_creator(bea, 10, 0)[0]] == [elsewhere.id]


@pytest.mark.db
def test_a_link_is_found_by_its_code_hash_and_uses_add_up(session_factory) -> None:
    with session_factory() as db:
        stored = SqlAlchemyTemporaryLinkRepository(db).add(link(uuid4(), uuid4(), code_hash="the-hash"))
        db.commit()

    for minute in (1, 2):  # two sessions, as two requests
        with session_factory() as db:
            SqlAlchemyTemporaryLinkRepository(db).record_use(stored.id, NOW + timedelta(minutes=minute))
            db.commit()

    with session_factory() as db:
        repository = SqlAlchemyTemporaryLinkRepository(db)
        found = repository.by_code_hash("the-hash")
        assert (found.id, found.uses, found.last_used_at) == (stored.id, 2, NOW + timedelta(minutes=2))
        assert repository.by_code_hash("another") is None


@pytest.mark.db
def test_the_purge_deletes_only_links_revoked_or_expired_before_the_date(session_factory) -> None:
    clip, ana = uuid4(), uuid4()
    with session_factory() as db:
        repository = SqlAlchemyTemporaryLinkRepository(db)
        active = repository.add(link(clip, ana))
        repository.add(replace(link(clip, ana), revoked_at=NOW - timedelta(days=40)))
        repository.add(replace(link(clip, ana), expires_at=NOW - timedelta(days=40)))
        recent = repository.add(replace(link(clip, ana), revoked_at=NOW - timedelta(days=1)))
        db.commit()

        assert repository.purge(NOW - timedelta(days=30)) == 2
        db.commit()
        assert {item.id for item in repository.all()} == {active.id, recent.id}
