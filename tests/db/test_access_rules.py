"""The access rules table (B-068): queries, the single rule per subject, action and scope, and the clip cleanup."""

from datetime import datetime, timezone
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
    Scope,
    Subject,
)
from app.modules.access.application.rules import DuplicateRuleError
from app.modules.access.infrastructure.models import AccessRuleModel
from app.modules.access.infrastructure.repository import SqlAlchemyAccessRuleRepository

NOW = datetime(2026, 11, 28, tzinfo=timezone.utc)


def rule(subject, scope, action=Action.VIEW, effect=Effect.BLOCK) -> AccessRule:
    return AccessRule(subject=subject, effect=effect, action=action, scope=scope, created_at=NOW)


@pytest.mark.db
def test_rules_round_trip_and_are_found_by_subject_action_and_scope(session_factory) -> None:
    ana = Subject.user(uuid4())
    clip = Scope.clip(uuid4())
    with session_factory() as db:
        repository = SqlAlchemyAccessRuleRepository(db)
        stored = repository.add(rule(ana, clip, Action.DOWNLOAD, Effect.ALLOW))
        repository.add(rule(ANONYMOUS, INSTANCE))
        db.commit()

    with session_factory() as db:
        repository = SqlAlchemyAccessRuleRepository(db)
        assert repository.get(stored.id) == stored
        assert repository.find(ana, Action.DOWNLOAD, clip) == stored
        assert repository.find(ana, Action.VIEW, clip) is None
        assert repository.find(ANONYMOUS, Action.VIEW, INSTANCE).scope == INSTANCE
        assert repository.of_scope(clip) == [stored]


@pytest.mark.db
def test_a_second_rule_for_the_same_subject_action_and_scope_is_refused(session_factory) -> None:
    # Ids that are not there are stored as "", not NULL: MySQL would let two NULL rows through.
    with session_factory() as db:
        repository = SqlAlchemyAccessRuleRepository(db)
        repository.add(rule(ANONYMOUS, INSTANCE))
        db.commit()
        with pytest.raises(DuplicateRuleError):
            repository.add(rule(ANONYMOUS, INSTANCE, effect=Effect.ALLOW))
        db.rollback()
        assert db.query(AccessRuleModel).count() == 1


@pytest.mark.db
def test_touching_brings_the_rules_of_the_clip_its_catalog_and_the_instance(session_factory) -> None:
    ana, bob = Subject.user(uuid4()), Subject.user(uuid4())
    category, tag, elsewhere = Scope.category(uuid4()), Scope.tag(uuid4()), Scope.category(uuid4())
    clip = ClipFacts(id=uuid4(), owner_id=uuid4(), category_ids=frozenset({category.id}), tag_ids=frozenset({tag.id}))
    wanted = [rule(REGISTERED, INSTANCE), rule(ana, Scope.clip(clip.id)), rule(REGISTERED, category), rule(ana, tag, Action.EMBED)]
    unwanted = [rule(bob, Scope.clip(clip.id)), rule(REGISTERED, elsewhere), rule(ANONYMOUS, category), rule(REGISTERED, Scope.clip(uuid4()))]
    with session_factory() as db:
        repository = SqlAlchemyAccessRuleRepository(db)
        ids = {repository.add(item).id for item in wanted}
        for item in unwanted:
            repository.add(item)
        db.commit()

        touching = repository.touching(clip, frozenset({REGISTERED, ana}))
        listing = repository.for_listing(frozenset({REGISTERED, ana}))

    assert {item.id for item in touching} == ids
    assert {(item.subject, item.scope) for item in listing} == {
        (REGISTERED, INSTANCE), (ana, Scope.clip(clip.id)), (REGISTERED, category), (REGISTERED, elsewhere),
        (REGISTERED, unwanted[3].scope),
    }


@pytest.mark.db
def test_removing_one_rule_or_those_of_a_clip(session_factory) -> None:
    clip = Scope.clip(uuid4())
    with session_factory() as db:
        repository = SqlAlchemyAccessRuleRepository(db)
        first = repository.add(rule(ANONYMOUS, clip))
        repository.add(rule(REGISTERED, clip, Action.DOWNLOAD))
        kept = repository.add(rule(ANONYMOUS, INSTANCE))
        repository.remove(first.id)
        assert repository.remove_of_clip(clip.id) == 1
        db.commit()
        assert [row.id for row in db.query(AccessRuleModel)] == [str(kept.id)]


@pytest.mark.db
def test_the_clip_deletion_flow_order_removes_the_rules(session_factory, monkeypatch) -> None:
    # From the step of the flow to the rows, through the same route the job runner uses.
    import app.modules.access.wiring as access_wiring
    from app.bootstrap.messaging import job_routes
    from app.modules.access.public import DeleteClipRules
    from app.modules.orchestration.flows.clip_deletion import CLIP_DELETION

    clip_id = uuid4()
    with session_factory() as db:
        SqlAlchemyAccessRuleRepository(db).add(rule(ANONYMOUS, Scope.clip(clip_id)))
        db.commit()
    monkeypatch.setattr(access_wiring, "SessionLocal", session_factory)
    [step] = [step for step in CLIP_DELETION.steps if step.name == "delete_access_rules"]
    order = step.order({"clip_id": str(clip_id)}, None)
    [route] = [route for route in job_routes() if route.order is DeleteClipRules]

    route.handler(order)

    with session_factory() as db:
        assert db.query(AccessRuleModel).count() == 0


@pytest.mark.db
def test_the_backoffice_console_names_users_categories_and_clips_from_the_database(session, owner) -> None:
    from io import BytesIO
    from uuid import UUID

    from app.modules.access.public import NewRule, ScopeType, SubjectType
    from app.modules.access.wiring import build_rules_console
    from app.modules.catalog.domain.catalog import VideoCategoryCreate
    from app.modules.catalog.infrastructure.repository import SqlAlchemyVideoCategoryRepository
    from app.modules.videos.application.upload_video import UploadVideoCommand
    from app.shared.domain.actor import Actor, Role
    from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
    from tests.db.builders import sql_upload_video

    SqlAlchemyVideoCategoryRepository(session).create(VideoCategoryCreate(name="Terror"))
    SqlAlchemyUnitOfWork(session).commit()
    owner_id = UUID(owner.id)
    clip = sql_upload_video(session).execute(
        UploadVideoCommand(owner_id=owner_id, title="Remontada", description="", original_filename="clip.mp4",
                           content_type="video/mp4", file=BytesIO(b"video")),
        Actor(id=owner_id, role=Role.USER),
    )
    admin = Actor(id=uuid4(), role=Role.ADMIN, name="boss")
    console = build_rules_console(session)

    console.add(admin, NewRule(SubjectType.USER, Effect.ALLOW, Action.VIEW, ScopeType.CATEGORY, username="owner", target="terror"))
    console.add(admin, NewRule(SubjectType.ANONYMOUS, Effect.BLOCK, Action.VIEW, ScopeType.CLIP, target=str(clip.id)))

    views = console.list(admin)
    assert [(view.subject_name, view.scope_name) for view in views] == [("owner", "Terror"), (None, "Remontada")]
    assert [view.rule.scope for view in console.of_clip(admin, clip.id)] == [Scope.clip(clip.id)]
