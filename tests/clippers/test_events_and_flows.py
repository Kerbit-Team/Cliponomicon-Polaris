"""What starts a recount (B-073): the clip and rule events, and which flow each one starts."""

from uuid import uuid4

import pytest

from app.modules.access.public import ANONYMOUS, INSTANCE, Action, ClipFacts, Effect, ManageRules, RulesChanged, Scope
from app.modules.clippers.public import RebuildClipperProfiles, RefreshClipperProfile
from app.modules.orchestration.domain.flows import StepAttempt
from app.modules.orchestration.flows.clippers import CLIPPER_REBUILD, CLIPPER_REFRESH
from app.modules.videos.application.update_video import UpdateVideo, UpdateVideoCommand
from app.modules.videos.public import ClipUpdated
from app.shared.domain.actor import Actor, Role
from tests.factories import make_video
from tests.fakes import (
    FakeAccessRuleRepository,
    FakeAuditLog,
    FakeClock,
    FakeOutbox,
    FakeUnitOfWork,
    FakeUserDirectory,
    FakeVideoRepository,
)

ATTEMPT = StepAttempt(number=1, last=True)


@pytest.mark.unit
def test_editing_a_clip_announces_it_with_its_owner():
    owner = Actor(id=uuid4(), role=Role.USER)
    videos, uow = FakeVideoRepository(), FakeUnitOfWork()
    clip = videos.add(make_video(owner_id=owner.id))

    UpdateVideo(videos, uow).execute(UpdateVideoCommand(video_id=clip.id, title="New"), owner)

    assert uow.saved_events == [ClipUpdated(clip_id=clip.id, owner_id=owner.id)]


@pytest.mark.unit
def test_adding_and_removing_a_rule_announce_its_scope_with_the_change():
    owner = Actor(id=uuid4(), role=Role.USER)
    admin = Actor(id=uuid4(), role=Role.ADMIN)
    clip = ClipFacts(id=uuid4(), owner_id=owner.id)
    outbox = FakeOutbox()
    manage = ManageRules(FakeAccessRuleRepository(), FakeUnitOfWork(), FakeAuditLog(), FakeClock(), FakeUserDirectory(), None, outbox)

    rule = manage.add(owner, ANONYMOUS, Effect.BLOCK, Action.VIEW, Scope.clip(clip.id), clip)
    manage.remove(owner, rule.id, clip)
    manage.add(admin, ANONYMOUS, Effect.BLOCK, Action.VIEW, INSTANCE)

    assert outbox.messages == [
        RulesChanged(scope_type="clip", scope_id=clip.id, clip_owner_id=owner.id),
        RulesChanged(scope_type="clip", scope_id=clip.id, clip_owner_id=owner.id),
        RulesChanged(scope_type="instance"),
    ]


def _data(event) -> dict:
    return event.model_dump(mode="json")


@pytest.mark.unit
def test_a_clip_or_a_clip_rule_recounts_its_owner_and_any_other_rule_everyone():
    owner = uuid4()
    edited = _data(ClipUpdated(clip_id=uuid4(), owner_id=owner))
    clip_rule = _data(RulesChanged(scope_type="clip", scope_id=uuid4(), clip_owner_id=owner))
    category_rule = _data(RulesChanged(scope_type="category", scope_id=uuid4()))
    instance_rule = _data(RulesChanged(scope_type="instance"))

    for data in (edited, clip_rule):
        assert CLIPPER_REFRESH.steps[0].order(CLIPPER_REFRESH.context(data), ATTEMPT) == RefreshClipperProfile(user_id=owner)
    assert CLIPPER_REBUILD.context(clip_rule) is None  # one owner is enough
    for data in (category_rule, instance_rule):
        assert CLIPPER_REFRESH.context(data) is None
        assert CLIPPER_REBUILD.steps[0].order(CLIPPER_REBUILD.context(data), ATTEMPT) == RebuildClipperProfiles()
    assert CLIPPER_REBUILD.one_running_per_context and not CLIPPER_REFRESH.one_running_per_context
