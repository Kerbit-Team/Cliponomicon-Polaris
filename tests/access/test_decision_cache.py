"""The cache of ACL answers (decision 27c, phase D)."""

import logging
from uuid import uuid4

import pytest

from app.modules.access.application.rules import CheckAccess, DeleteClipRules, ManageRules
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
    view_filter,
)
from app.modules.access.infrastructure.decision_cache import decode_filter, encode_filter
from app.shared.domain.actor import Actor, Role
from tests.fakes import (
    CountingAccessRuleRepository,
    FakeAuditLog,
    FakeClock,
    FakeDecisionCache,
    FakeUnitOfWork,
    FakeUserDirectory,
)

owner = Actor(id=uuid4(), role=Role.USER, name="owner")
ana = Actor(id=uuid4(), role=Role.USER, name="ana")
clip = ClipFacts(id=uuid4(), owner_id=owner.id, category_ids=frozenset({uuid4()}))


def _setup(rules=()):
    store, cache = CountingAccessRuleRepository(rules), FakeDecisionCache()
    manage = ManageRules(store, FakeUnitOfWork(), FakeAuditLog(), FakeClock(), FakeUserDirectory(), cache)
    return store, cache, CheckAccess(store, cache), manage


@pytest.mark.unit
def test_a_repeated_question_is_answered_from_the_cache() -> None:
    store, _, access, _ = _setup([AccessRule(ANONYMOUS, Effect.BLOCK, Action.VIEW, Scope.clip(clip.id))])

    answers = [access.can(None, Action.VIEW, clip) for _ in range(3)]
    filters = [access.view_filter(None) for _ in range(3)]

    assert answers == [False] * 3 and len(set(filters)) == 1
    assert store.reads == 2  # one for can, one for the listing filter


@pytest.mark.unit
def test_a_rule_change_drops_every_cached_answer() -> None:
    store, cache, access, manage = _setup()
    assert access.can(None, Action.VIEW, clip) is True

    rule = manage.add(owner, ANONYMOUS, Effect.BLOCK, Action.VIEW, Scope.clip(clip.id), clip)
    assert access.can(None, Action.VIEW, clip) is False
    manage.remove(owner, rule.id, clip)

    assert access.can(None, Action.VIEW, clip) is True
    assert cache.flushes == 2


@pytest.mark.unit
def test_an_answer_computed_while_a_rule_changes_is_not_reused() -> None:
    store, cache, access, _ = _setup()

    class FlushWhileReading(CountingAccessRuleRepository):
        def touching(self, clip_, subjects):
            cache.forget_all()  # another request changes a rule right now
            return super().touching(clip_, subjects)

    racing = CheckAccess(FlushWhileReading(), cache)
    racing.can(None, Action.VIEW, clip)

    assert access.can(None, Action.VIEW, clip) is True and store.reads == 1  # computed again, not read


@pytest.mark.unit
def test_the_answer_depends_on_role_action_and_the_clip_as_it_is_now() -> None:
    store, _, access, _ = _setup([AccessRule(REGISTERED, Effect.BLOCK, Action.VIEW, Scope.clip(clip.id))])
    admin = Actor(id=ana.id, role=Role.ADMIN, name="ana")
    moved = ClipFacts(id=clip.id, owner_id=clip.owner_id, category_ids=frozenset({uuid4()}))

    assert access.can(ana, Action.VIEW, clip) is False
    assert access.can(admin, Action.VIEW, clip) is True  # same user, new role: not the old answer
    access.can(ana, Action.DOWNLOAD, clip)
    access.can(ana, Action.VIEW, moved)  # its category changed

    assert store.reads == 4


@pytest.mark.unit
def test_without_the_cache_the_answer_comes_from_the_database_and_is_logged(caplog) -> None:
    store, cache, access, manage = _setup([AccessRule(ANONYMOUS, Effect.BLOCK, Action.VIEW, Scope.clip(clip.id))])
    cache.broken = True

    with caplog.at_level(logging.WARNING):
        assert access.can(None, Action.VIEW, clip) is False
        assert not access.view_filter(None).admits(clip)
        manage.add(owner, REGISTERED, Effect.BLOCK, Action.VIEW, Scope.clip(clip.id), clip)  # still saved

    assert store.reads == 2 and len(store.rules) == 2
    assert "deciding from the database" in caplog.text and "may be stale" in caplog.text


@pytest.mark.unit
def test_deleting_the_rules_of_a_deleted_clip_flushes_only_if_there_were_some() -> None:
    store, cache, _, _ = _setup([AccessRule(ANONYMOUS, Effect.BLOCK, Action.VIEW, Scope.clip(clip.id))])
    job = DeleteClipRules(store, FakeUnitOfWork(), cache)

    job.execute(clip.id)
    job.execute(clip.id)

    assert cache.flushes == 1


@pytest.mark.unit
def test_an_upload_with_rules_flushes_after_its_commit(user_factory, video_storage) -> None:
    from io import BytesIO

    from app.modules.access.public import RuleSpec
    from app.modules.videos.application.upload_video import UploadVideo, UploadVideoCommand
    from tests.fakes import FakeAccessRuleRepository, FakeVideoRepository

    user, unit_of_work, cache = user_factory(), FakeUnitOfWork(), FakeDecisionCache()
    commits_at_flush = []
    cache_forget = cache.forget_all
    cache.forget_all = lambda: (commits_at_flush.append(unit_of_work.commits), cache_forget())
    manage = ManageRules(FakeAccessRuleRepository(), unit_of_work, FakeAuditLog(), FakeClock(), FakeUserDirectory(), cache)
    upload = UploadVideo(FakeVideoRepository(), video_storage, unit_of_work, manage)

    upload.execute(
        UploadVideoCommand(owner_id=user.id, title="Clip", description="", original_filename="clip.mp4",
                           content_type="video/mp4", file=BytesIO(b"video"),
                           access_rules=[RuleSpec(ANONYMOUS, Effect.BLOCK, Action.VIEW)]),
        user,
    )

    assert commits_at_flush == [1]


@pytest.mark.unit
def test_the_listing_filter_survives_its_encoding() -> None:
    rules = [
        AccessRule(ANONYMOUS, Effect.BLOCK, Action.VIEW, Scope.clip(clip.id)),
        AccessRule(ANONYMOUS, Effect.ALLOW, Action.VIEW, Scope.clip(uuid4())),
        AccessRule(ANONYMOUS, Effect.BLOCK, Action.VIEW, Scope.category(uuid4())),
        AccessRule(ANONYMOUS, Effect.ALLOW, Action.VIEW, Scope.tag(uuid4())),
        AccessRule(Subject.user(ana.id), Effect.BLOCK, Action.VIEW, Scope.category(uuid4())),
        AccessRule(Subject.user(ana.id), Effect.ALLOW, Action.VIEW, Scope.tag(uuid4())),
        AccessRule(REGISTERED, Effect.BLOCK, Action.VIEW, Scope.category(uuid4())),
        AccessRule(REGISTERED, Effect.BLOCK, Action.VIEW, INSTANCE),
    ]
    filters = [view_filter(rules, actor) for actor in (None, ana, owner)]
    assert all(f.named_blocked and f.named_allowed and f.group_blocked for f in filters[1:2])
    for access in filters:
        assert decode_filter(encode_filter(access)) == access


@pytest.mark.unit
def test_after_a_failure_redis_is_left_alone_for_a_while(monkeypatch) -> None:
    from redis.exceptions import ConnectionError as RedisConnectionError

    from app.modules.access.domain.ports import DecisionCacheUnavailable
    from app.modules.access.infrastructure.decision_cache import PAUSE_AFTER_FAILURE_SECONDS, RedisAccessDecisionCache

    class DownRedis:
        calls = 0

        def get(self, key):
            DownRedis.calls += 1
            raise RedisConnectionError("no route to host")

    now = [1000.0]
    monkeypatch.setattr(RedisAccessDecisionCache, "_paused_until", 0.0)
    cache = RedisAccessDecisionCache(DownRedis(), clock=lambda: now[0])

    for _ in range(3):
        with pytest.raises(DecisionCacheUnavailable):
            cache.generation()
    assert DownRedis.calls == 1  # the next two did not wait for Redis

    now[0] += PAUSE_AFTER_FAILURE_SECONDS + 1
    with pytest.raises(DecisionCacheUnavailable):
        cache.generation()
    assert DownRedis.calls == 2


@pytest.mark.unit
def test_an_answer_in_an_old_format_is_a_miss() -> None:
    from app.modules.access.infrastructure.decision_cache import RedisAccessDecisionCache

    class OldRedis:
        def get(self, key):
            return '{"everything": false}'  # another version's format, without most fields

    assert RedisAccessDecisionCache(OldRedis()).view_filter("0", "anonymous") is None
