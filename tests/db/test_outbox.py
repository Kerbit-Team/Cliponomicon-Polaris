from uuid import UUID

import pytest
from sqlalchemy import select

from app.modules.videos.application.delete_video import DeleteVideo
from app.modules.videos.infrastructure.repository import SqlAlchemyVideoRepository
from app.shared.domain.actor import Actor, Role
from app.shared.domain.events import DomainEvent, RecordsEvents
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from app.shared.infrastructure.logging import request_id_context
from app.shared.infrastructure.messaging.context import (
    close_actor_slot,
    handling_message,
    open_actor_slot,
    remember_actor,
)
from app.shared.infrastructure.messaging.outbox import OutboxMessageModel
from app.shared.infrastructure.messaging.processed_messages import (
    ProcessedMessageModel,
    SqlAlchemyProcessedMessages,
)
from tests.db.test_unit_of_work import _upload
from tests.fakes import FakeVideoStorage


class Pinged(DomainEvent):
    event_type = "tests.thing.pinged"
    module = "tests"

    value: int


class Thing(RecordsEvents):
    pass


@pytest.mark.db
def test_an_upload_writes_its_event_to_the_outbox_with_the_request_context(session, read, owner) -> None:
    request_token = request_id_context.set("req-123")
    slot_token = open_actor_slot()
    try:
        remember_actor(owner.id)
        video = _upload(session, UUID(owner.id))
    finally:
        close_actor_slot(slot_token)
        request_id_context.reset(request_token)

    [row] = read(select(OutboxMessageModel))
    assert (row.module, row.message_type, row.subject) == (
        "videos",
        "videos.clip.created",
        "cliponomicon.events.videos.clip.created",
    )
    assert row.published_at is None and row.attempts == 0
    envelope = row.envelope
    assert envelope["specversion"] == "1.0" and envelope["id"] == row.message_id
    assert envelope["source"] == "cliponomicon/videos" and envelope["dataversion"] == 1
    assert envelope["correlationid"] == "req-123" and envelope["actorid"] == owner.id
    assert envelope["causationid"] is None
    assert envelope["data"]["clip_id"] == str(video.id) and envelope["data"]["title"] == "Clip"


@pytest.mark.db
def test_a_delete_writes_its_event(session, read, owner) -> None:
    video = _upload(session, UUID(owner.id))
    actor = Actor(id=UUID(owner.id), role=Role.USER)

    DeleteVideo(SqlAlchemyVideoRepository(session), FakeVideoStorage(), SqlAlchemyUnitOfWork(session)).execute(
        video.id, actor
    )

    rows = read(select(OutboxMessageModel).order_by(OutboxMessageModel.sequence))
    assert [row.message_type for row in rows] == ["videos.clip.created", "videos.clip.deleted"]
    assert rows[0].sequence < rows[1].sequence
    assert rows[1].envelope["data"]["clip_id"] == str(video.id)


@pytest.mark.db
def test_a_failed_commit_writes_no_event_and_keeps_it_for_a_retry(session, read, owner) -> None:
    unit_of_work = SqlAlchemyUnitOfWork(session)
    thing = Thing()
    thing.record_event(Pinged(value=1))
    unit_of_work.track(thing)

    def broken_commit() -> None:
        raise RuntimeError("database went away")

    session.commit = broken_commit
    with pytest.raises(RuntimeError):
        unit_of_work.commit()
    session.rollback()

    assert read(select(OutboxMessageModel)) == []
    assert [event.value for event in thing.pull_events()] == [1]


@pytest.mark.db
def test_events_emitted_while_handling_a_message_continue_its_chain(session, read) -> None:
    unit_of_work = SqlAlchemyUnitOfWork(session)
    thing = Thing()
    with handling_message(correlation_id="chain-1", message_id="msg-9"):
        thing.record_event(Pinged(value=2))
        unit_of_work.track(thing, thing)  # tracking twice saves the events once
        unit_of_work.commit()

    [row] = read(select(OutboxMessageModel))
    assert row.envelope["correlationid"] == "chain-1" and row.envelope["causationid"] == "msg-9"
    assert row.envelope["actorid"] is None


@pytest.mark.db
def test_a_commit_without_events_writes_nothing(session, read) -> None:
    unit_of_work = SqlAlchemyUnitOfWork(session)
    unit_of_work.track(Thing())
    unit_of_work.commit()

    assert read(select(OutboxMessageModel)) == []


@pytest.mark.db
def test_processed_messages_let_a_consumer_handle_a_message_once(session, read) -> None:
    processed = SqlAlchemyProcessedMessages(session)

    assert processed.first_time("notifications", "msg-1") is True
    assert processed.first_time("notifications", "msg-1") is False
    assert processed.first_time("orchestrator", "msg-1") is True  # each consumer keeps its own list
    session.rollback()  # the consumer's effect failed: the notes go too
    assert read(select(ProcessedMessageModel)) == []

    assert processed.first_time("notifications", "msg-1") is True
    session.commit()
    assert [(row.consumer, row.message_id) for row in read(select(ProcessedMessageModel))] == [
        ("notifications", "msg-1")
    ]
    assert SqlAlchemyProcessedMessages(session).first_time("notifications", "msg-1") is False
