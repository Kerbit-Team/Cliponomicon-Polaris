from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.modules.videos.public import ClipCreated
from app.shared.domain.events import Envelope
from tests.factories import make_video


@pytest.mark.unit
def test_an_envelope_follows_cloudevents_with_our_extensions() -> None:
    clip_id, owner_id = uuid4(), uuid4()
    event = ClipCreated(
        clip_id=clip_id,
        owner_id=owner_id,
        title="Clip",
        original_filename="clip.mp4",
        is_registered_only=False,
        created_at=datetime(2026, 11, 26, tzinfo=UTC),
    )

    envelope = Envelope.wrap(
        event, correlation_id="req-1", actor_id=str(owner_id)
    ).model_dump(mode="json")

    assert ClipCreated.subject() == "cliponomicon.events.videos.clip.created"
    assert {
        key: envelope[key]
        for key in ("specversion", "source", "type", "dataversion", "datacontenttype")
    } == {
        "specversion": "1.0",
        "source": "cliponomicon/videos",
        "type": "videos.clip.created",
        "dataversion": 1,
        "datacontenttype": "application/json",
    }
    assert envelope["correlationid"] == "req-1" and envelope["causationid"] is None
    assert envelope["data"]["clip_id"] == str(clip_id) and envelope["time"]
    assert Envelope.model_validate(envelope).data == envelope["data"]


@pytest.mark.unit
def test_entities_hand_their_events_once_and_keep_them_out_of_equality() -> None:
    video = make_video()
    twin = make_video(
        id=video.id,
        owner_id=video.owner_id,
        created_at=video.created_at,
        updated_at=video.updated_at,
    )
    video.announce_deleted()

    twin.owner = video.owner
    assert video == twin  # recorded events are not part of the data
    assert [event.event_type for event in video.pull_events()] == [
        "videos.clip.deleted"
    ]
    assert video.pull_events() == []


@pytest.mark.unit
def test_the_actor_set_by_a_dependency_in_another_thread_reaches_the_route() -> None:
    import contextvars
    from concurrent.futures import ThreadPoolExecutor

    from app.shared.infrastructure.messaging.context import (
        close_actor_slot,
        current_actor_id,
        open_actor_slot,
        remember_actor,
    )

    token = open_actor_slot()
    try:
        # FastAPI runs a sync dependency like this: in a thread, with a copy of the context.
        with ThreadPoolExecutor(1) as pool:
            pool.submit(
                contextvars.copy_context().run, remember_actor, "user-7"
            ).result()
        assert current_actor_id() == "user-7"
    finally:
        close_actor_slot(token)
    assert current_actor_id() is None
