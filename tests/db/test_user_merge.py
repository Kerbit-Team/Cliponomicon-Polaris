"""Merging accounts against the database (B-082): unique columns, the outbox and the flow's last step."""

from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.modules.accounts.application.merge import MergeUsers, MergeUsersCommand
from app.modules.accounts.domain.merge import MergeSide, merged_username
from app.modules.accounts.infrastructure.models import UserModel
from app.modules.accounts.infrastructure.repository import SqlAlchemyUserRepository
from app.modules.accounts.infrastructure.sessions import SqlAlchemySessionRepository
from app.shared.infrastructure.audit import SqlAlchemyAuditLog
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from app.shared.infrastructure.messaging.outbox import OutboxMessageModel, SqlAlchemyOutbox
from tests.fakes import FakeClock


def _user(session_factory, username: str, **columns) -> UUID:
    with session_factory() as db:
        model = UserModel(username=username, password_hash="hashed", ldap=False, is_active=True, **columns)
        db.add(model)
        db.commit()
        return UUID(model.id)


@pytest.fixture
def accounts(session_factory):
    root = _user(session_factory, "root", role="super_admin")
    ana = _user(session_factory, "ana", role="user", display_name="Ana local")
    sso = _user(
        session_factory, "ana.sso", role="user", auth_provider="oidc", oidc_subject="subject-ana",
        oidc_email="ana@example.com", oidc_groups='["clips"]',
    )
    return root, ana, sso


def _merge(session_factory, actor_id: UUID, command: MergeUsersCommand):
    with session_factory() as db:
        users = SqlAlchemyUserRepository(db)
        merge = MergeUsers(
            users, SqlAlchemySessionRepository(db), SqlAlchemyUnitOfWork(db), SqlAlchemyAuditLog(db),
            SqlAlchemyOutbox(db), FakeClock(),
        )
        return merge.execute(users.get_by_id(actor_id), command)


@pytest.mark.db
def test_the_survivor_takes_the_unique_username_and_sso_subject_of_the_removed_account(session_factory, accounts, read) -> None:
    root, ana, sso = accounts

    _merge(session_factory, root, MergeUsersCommand(ana, sso, {"username": MergeSide.REMOVED}))

    survivor, removed = (read(select(UserModel).where(UserModel.id == str(i)))[0] for i in (ana, sso))
    assert (survivor.username, survivor.display_name, survivor.auth_provider) == ("ana.sso", "Ana local", "oidc")
    assert (survivor.oidc_subject, survivor.oidc_email, survivor.oidc_groups) == ("subject-ana", "ana@example.com", '["clips"]')
    assert (removed.username, removed.is_active, removed.oidc_subject) == (merged_username(sso), False, None)
    [message] = read(select(OutboxMessageModel))
    assert message.message_type == "accounts.users.merged"
    assert message.envelope["data"] == {"survivor_id": str(ana), "removed_id": str(sso)}


@pytest.mark.db
def test_the_merge_flow_starts_with_the_event_and_its_last_step_deletes_the_removed_account(
    session_factory, accounts, read, monkeypatch
) -> None:
    # From the event to the deleted row, through the same route the job runner uses.
    import app.modules.accounts.wiring as accounts_wiring
    from app.bootstrap.messaging import job_routes
    from app.modules.accounts.public import DeleteMergedUser
    from app.modules.orchestration.flows import FLOWS
    from app.modules.orchestration.flows.user_merge import USER_MERGE

    root, ana, sso = accounts
    _merge(session_factory, root, MergeUsersCommand(sso, ana))
    [message] = read(select(OutboxMessageModel))
    monkeypatch.setattr(accounts_wiring, "SessionLocal", session_factory)

    assert USER_MERGE in FLOWS
    context = USER_MERGE.context(message.envelope["data"])
    order = USER_MERGE.steps[-1].order(context, None)
    [route] = [route for route in job_routes() if route.order is DeleteMergedUser]
    route.handler(order)
    route.handler(order)  # a repeated order does nothing

    assert {user.username for user in read(select(UserModel))} == {"root", "ana.sso"}


@pytest.mark.db
def test_a_second_merge_of_the_same_pair_is_refused_and_keeps_the_sso_identity(session_factory, accounts, read) -> None:
    from app.modules.accounts.domain.merge import MergeNotAllowedError, MergeRefusal

    root, ana, sso = accounts
    _merge(session_factory, root, MergeUsersCommand(ana, sso))

    with pytest.raises(MergeNotAllowedError) as again:
        _merge(session_factory, root, MergeUsersCommand(ana, sso))

    assert again.value.refusal == MergeRefusal.INACTIVE
    [survivor] = read(select(UserModel).where(UserModel.id == str(ana)))
    assert survivor.oidc_subject == "subject-ana"
    assert len(read(select(OutboxMessageModel))) == 1


# --- The whole flow (phase B): every module moves what the removed account had ------------------


def _clip(session_factory, owner_id: UUID) -> UUID:
    from io import BytesIO

    from sqlalchemy import update

    from app.modules.videos.application.upload_video import UploadVideoCommand
    from app.modules.videos.infrastructure.models import VideoModel
    from app.shared.domain.actor import Actor, Role
    from tests.db.builders import sql_upload_video

    with session_factory() as db:
        clip = sql_upload_video(db).execute(
            UploadVideoCommand(
                owner_id=owner_id, title="clip", description="", original_filename="clip.mp4",
                content_type="video/mp4", file=BytesIO(b"video"),
            ),
            Actor(id=owner_id, role=Role.USER),
        )
        db.execute(update(VideoModel).where(VideoModel.id == str(clip.id)).values(processing_status="ready"))
        db.commit()
        return clip.id


@pytest.mark.db
def test_the_merge_flow_moves_everything_and_leaves_no_repeats(session_factory, accounts, read, monkeypatch) -> None:
    from datetime import timedelta

    import app.modules.access.wiring as access_wiring
    import app.modules.accounts.wiring as accounts_wiring
    import app.modules.clippers.wiring as clippers_wiring
    import app.modules.interactions.wiring as interactions_wiring
    import app.modules.videos.wiring as videos_wiring
    from app.bootstrap.messaging import job_routes
    from app.modules.access.infrastructure.models import AccessRuleModel, TemporaryLinkModel
    from app.modules.access.infrastructure.repository import SqlAlchemyAccessRuleRepository
    from app.modules.access.public import AccessRule, Action, Effect, Scope, Subject
    from app.modules.clippers.infrastructure.models import ClipperProfileModel
    from app.modules.interactions.domain.views import ViewOrigin
    from app.modules.interactions.infrastructure.models import (
        VideoCommentModel,
        VideoFavoriteModel,
        VideoReactionModel,
        VideoViewModel,
    )
    from app.modules.interactions.infrastructure.repository import (
        SqlAlchemyInteractionRepository,
        SqlAlchemyViewRepository,
    )
    from app.modules.orchestration.flows.user_merge import USER_MERGE
    from app.modules.videos.infrastructure.models import VideoModel
    from app.modules.videos.infrastructure.repository import SqlAlchemyVideoRepository
    from app.shared.infrastructure.db.types import utc_now

    root, ana, sso = accounts
    own_clip, their_clip = _clip(session_factory, ana), _clip(session_factory, sso)
    now = utc_now()
    with session_factory() as db:
        likes, views = SqlAlchemyInteractionRepository(db), SqlAlchemyViewRepository(db)
        for user in (ana, sso):  # the same favourite, view and reaction in both accounts
            likes.add_favorite(own_clip, user)
            likes.set_reaction(own_clip, user, "👍")
            views.record_view(own_clip, user, now, ViewOrigin.DIRECT, None)
        likes.add_favorite(their_clip, sso)
        SqlAlchemyVideoRepository(db).change_favorite_counts([own_clip], 2)
        SqlAlchemyVideoRepository(db).change_favorite_counts([their_clip], 1)
        likes.set_reaction(own_clip, sso, "🔥")
        db.add(VideoCommentModel(video_id=str(own_clip), author_id=str(sso), text="hola", created_at=now))
        rules = SqlAlchemyAccessRuleRepository(db)
        rules.add(AccessRule(Subject.user(ana), Effect.ALLOW, Action.DOWNLOAD, Scope.clip(own_clip), created_at=now))
        rules.add(AccessRule(Subject.user(sso), Effect.BLOCK, Action.DOWNLOAD, Scope.clip(own_clip), created_at=now))
        db.add(
            TemporaryLinkModel(
                id=str(uuid4()), clip_id=str(their_clip), code_hash="h" * 64, code_prefix="abcdef", audience="anyone",
                actions="view", expires_at=now + timedelta(days=1), created_by=str(sso), created_at=now,
            )
        )
        db.add(ClipperProfileModel(user_id=str(sso), username="ana.sso", clip_count=1, star_clip_id=str(their_clip)))
        db.commit()

    _merge(session_factory, root, MergeUsersCommand(ana, sso))
    for module in (accounts_wiring, videos_wiring, interactions_wiring, access_wiring, clippers_wiring):
        monkeypatch.setattr(module, "SessionLocal", session_factory)
    [message] = read(select(OutboxMessageModel).where(OutboxMessageModel.message_type == "accounts.users.merged"))
    context = USER_MERGE.context(message.envelope["data"])
    routes = {route.order: route.handler for route in job_routes()}
    for _ in range(2):  # every step may run twice
        for step in USER_MERGE.steps:
            order = step.order(context, None)
            routes[type(order)](order)

    assert {user.username for user in read(select(UserModel))} == {"root", "ana"}
    assert {clip.owner_id for clip in read(select(VideoModel))} == {str(ana)}
    assert {(f.video_id, f.user_id) for f in read(select(VideoFavoriteModel))} == {
        (str(own_clip), str(ana)), (str(their_clip), str(ana)),
    }
    counts = {clip.id: clip.favorite_count for clip in read(select(VideoModel))}
    assert counts == {str(own_clip): 1, str(their_clip): 1}
    [view] = read(select(VideoViewModel))
    assert (view.user_id, view.view_count, view.seen) == (str(ana), 2, True)
    assert sorted(r.reaction_type for r in read(select(VideoReactionModel))) == ["👍", "🔥"]
    assert [c.author_id for c in read(select(VideoCommentModel))] == [str(ana)]
    [rule] = read(select(AccessRuleModel))
    assert (rule.subject_id, rule.effect) == (str(ana), "block")
    assert [link.created_by for link in read(select(TemporaryLinkModel))] == [str(ana)]
    [profile] = read(select(ClipperProfileModel))
    assert (profile.user_id, profile.clip_count, profile.star_clip_id) == (str(ana), 2, str(their_clip))
