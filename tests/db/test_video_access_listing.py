"""The ACL's SQL filter on ``videos`` gives the same answer as ``ViewFilter.admits`` (B-068)."""

import itertools
import random
from io import BytesIO
from uuid import UUID, uuid4

import pytest

from app.modules.access.public import (
    ANONYMOUS,
    INSTANCE,
    REGISTERED,
    AccessRule,
    Action,
    Effect,
    Scope,
    Subject,
)
from app.modules.access.domain.rules import view_filter
from app.modules.catalog.domain.catalog import VideoCategoryCreate, VideoTagCreate
from app.modules.catalog.infrastructure.repository import SqlAlchemyVideoCategoryRepository, SqlAlchemyVideoTagRepository
from app.modules.videos.application.access import clip_facts
from app.modules.videos.application.upload_video import UploadVideoCommand
from app.modules.videos.domain.ports import VideoListFilters
from app.modules.videos.infrastructure.repository import SqlAlchemyVideoRepository
from app.shared.domain.actor import Actor, Role
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from tests.db.builders import sql_upload_video


@pytest.mark.db
def test_the_sql_filter_agrees_with_the_domain_filter_on_random_rule_sets(session, owner) -> None:
    owner_id = UUID(owner.id)
    categories = [SqlAlchemyVideoCategoryRepository(session).create(VideoCategoryCreate(name=f"c{i}")) for i in range(2)]
    tags = [SqlAlchemyVideoTagRepository(session).create(VideoTagCreate(name=f"t{i}")) for i in range(2)]
    SqlAlchemyUnitOfWork(session).commit()
    mixes = [(), (0,), (1,), (0, 1)]
    uploader = Actor(id=owner_id, role=Role.USER)
    clips = [
        sql_upload_video(session).execute(
            UploadVideoCommand(
                owner_id=owner_id, title=f"{cats}{tgs}", description="", original_filename="clip.mp4",
                content_type="video/mp4", file=BytesIO(b"video"),
                category_ids=[categories[i].id for i in cats], tag_ids=[tags[i].id for i in tgs],
            ),
            uploader,
        )
        for cats, tgs in itertools.product(mixes, mixes)
    ]
    facts = [clip_facts(clip) for clip in clips]
    scopes = [INSTANCE, *(Scope.category(c.id) for c in categories), *(Scope.tag(t.id) for t in tags)]
    scopes += [Scope.clip(clip.id) for clip in clips[:4]]
    ana, bob, stranger = (Actor(id=uuid4(), role=Role.USER) for _ in range(3))
    subjects = [ANONYMOUS, REGISTERED, Subject.user(ana.id), Subject.user(bob.id)]
    keys = list(itertools.product(subjects, scopes))
    repository, generator = SqlAlchemyVideoRepository(session), random.Random(27)

    for _ in range(60):
        rules = [
            AccessRule(subject, generator.choice((Effect.ALLOW, Effect.BLOCK)), Action.VIEW, scope)
            for subject, scope in generator.sample(keys, generator.randint(0, 8))
        ]
        for actor in (None, ana, bob, stranger, uploader):
            access = view_filter(rules, actor)
            listed = repository.list_visible(filters=VideoListFilters(access=access), limit=100, offset=0)
            expected = {fact.id for fact in facts if access.admits(fact)}
            assert {clip.id for clip in listed.items} == expected and listed.total == len(expected), (rules, actor)


@pytest.mark.db
def test_the_upload_saves_the_clip_and_its_rules_in_one_commit(session, session_factory, owner) -> None:
    from app.modules.access.infrastructure.repository import SqlAlchemyAccessRuleRepository
    from app.modules.access.public import RuleSpec

    owner_id = UUID(owner.id)
    clip = sql_upload_video(session).execute(
        UploadVideoCommand(
            owner_id=owner_id, title="Clip", description="", original_filename="clip.mp4",
            content_type="video/mp4", file=BytesIO(b"video"),
            access_rules=[RuleSpec(ANONYMOUS, Effect.BLOCK, Action.VIEW)],
        ),
        Actor(id=owner_id, role=Role.USER),
    )

    with session_factory() as other:
        [saved] = SqlAlchemyAccessRuleRepository(other).of_scope(Scope.clip(clip.id))
        anonymous = view_filter(SqlAlchemyAccessRuleRepository(other).for_listing({ANONYMOUS}), None)
        listed = SqlAlchemyVideoRepository(other).list_visible(filters=VideoListFilters(access=anonymous), limit=10, offset=0)
    assert (saved.subject, saved.effect, saved.created_by) == (ANONYMOUS, Effect.BLOCK, owner_id)
    assert listed.total == 0


@pytest.mark.db
def test_a_page_counts_only_the_clips_the_visitor_may_see(session, owner) -> None:
    owner_id = UUID(owner.id)
    uploader = Actor(id=owner_id, role=Role.USER)
    clips = [
        sql_upload_video(session).execute(
            UploadVideoCommand(owner_id=owner_id, title=f"c{i}", description="", original_filename="clip.mp4",
                               content_type="video/mp4", file=BytesIO(b"video")),
            uploader,
        )
        for i in range(7)
    ]
    blocked = {clips[i].id for i in (0, 2, 4)}
    access = view_filter([AccessRule(ANONYMOUS, Effect.BLOCK, Action.VIEW, Scope.clip(c)) for c in blocked], None)
    repository = SqlAlchemyVideoRepository(session)

    pages = [repository.list_visible(filters=VideoListFilters(access=access), limit=2, offset=o) for o in (0, 2, 4)]

    assert [page.total for page in pages] == [4, 4, 4]
    assert [len(page.items) for page in pages] == [2, 2, 0]
    seen = [clip.id for page in pages for clip in page.items]
    assert len(set(seen)) == 4 and not blocked & set(seen)
