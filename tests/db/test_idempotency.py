"""The keys of repeated requests in SQL: saved apart from the request's own changes (B-107)."""

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.modules.catalog.infrastructure.models import VideoTagModel
from app.shared.infrastructure.db.types import utc_now
from app.shared.infrastructure.idempotency import IdempotencyRecordModel, IdempotencyRepository

KEY = {"scope": "videos.upload", "user_id": "u1", "key": "k1"}


@pytest.fixture
def keys(session_factory) -> IdempotencyRepository:
    return IdempotencyRepository(session_factory)


@pytest.mark.db
def test_a_key_is_reserved_once(keys) -> None:
    assert keys.get(**KEY) is None
    record, created = keys.start(**KEY, request_hash="h1")
    again, created_again = keys.start(**KEY, request_hash="h2")

    assert (created, created_again) == (True, False)
    assert (again.id, again.request_hash, again.status) == (record.id, "h1", "processing")
    assert keys.start(**{**KEY, "user_id": "u2"}, request_hash="h1")[1]  # the key of another user is another key


@pytest.mark.db
def test_a_key_is_completed_failed_or_freed(keys) -> None:
    record, _ = keys.start(**KEY, request_hash="h1")

    keys.fail(record, "disk full")
    failed = keys.get(**KEY)
    assert (failed.status, failed.error_message) == ("failed", "disk full")

    keys.complete(failed, response_status_code=201, response_body={"id": "v1"})
    done = keys.get(**KEY)
    assert (done.status, done.response_status_code, done.response_body) == ("completed", 201, {"id": "v1"})
    assert done.error_message is None

    keys.delete(done)
    assert keys.get(**KEY) is None


@pytest.mark.db
def test_a_key_does_not_save_what_the_request_has_pending(keys, session, read) -> None:
    session.add(VideoTagModel(name="pending"))  # not flushed: SQLite takes one writer; ./run engines tests it written
    record, _ = keys.start(**KEY, request_hash="h1")
    keys.start(**KEY, request_hash="h1")
    keys.complete(record, response_status_code=201, response_body={})

    assert read(select(VideoTagModel.name)) == []
    session.commit()
    assert read(select(VideoTagModel.name)) == ["pending"]


@pytest.mark.db
def test_only_an_abandoned_key_is_taken_over_and_only_once(keys) -> None:
    record, _ = keys.start(**KEY, request_hash="h1")
    assert not keys.take_over(record, idle_for=timedelta(minutes=15))  # still working

    with keys.session_factory() as session:
        session.get(IdempotencyRecordModel, record.id).updated_at = utc_now() - timedelta(minutes=16)
        session.commit()
    assert keys.take_over(record, idle_for=timedelta(minutes=15))
    assert not keys.take_over(record, idle_for=timedelta(minutes=15))  # a second repeat at once loses


@pytest.mark.db
def test_a_saved_key_keeps_its_resource_and_is_not_taken_over(keys) -> None:
    record, _ = keys.start(**KEY, request_hash="h1")
    keys.mark_saved(record, "v1")

    saved = keys.get(**KEY)
    assert (saved.status, saved.response_body) == ("saved", {"id": "v1"})
    assert not keys.take_over(saved, idle_for=timedelta(0))
