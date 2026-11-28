from datetime import datetime, timedelta

import pytest

from app.modules.media.application.worker_events import ListWorkerEvents
from app.modules.media.domain.operations import WorkerEvent, WorkerEventFilters
from tests.fakes import FakeWorkerEventLog


@pytest.mark.unit
def test_list_worker_events_pages_newest_first() -> None:
    now = datetime(2026, 11, 26, 12, 0)
    events = [
        WorkerEvent(str(i), "video.processing.failed" if i % 2 else "video.processing.ready", "error" if i % 2 else "info",
                    f"message {i}", None, None, "jaimito_worker", None, now - timedelta(minutes=i))
        for i in range(5)
    ]

    page = ListWorkerEvents(FakeWorkerEventLog(events)).execute(WorkerEventFilters(level="error"), limit=1, offset=0)

    assert page.total == 2 and [event.id for event in page.items] == ["1"]
