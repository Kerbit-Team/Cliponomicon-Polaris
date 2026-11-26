from datetime import datetime

import pytest

from app.shared.domain.audit import AuditFilters
from app.shared.infrastructure.audit import AuditEntryModel, SqlAlchemyAuditTrail


def _seed(session_factory) -> list[str]:
    rows = [
        ("root", "user.update", "user", "u-1", "success", {"changes": {"role": {"before": "user", "after": "admin"}}}, 10),
        ("root", "queue.job.requeue", "queue_job", "job-9", "failed", {"reason": "not_found"}, 11),
        ("boss", "video.delete", "video", "v-7", "success", None, 12),
    ]
    with session_factory() as setup:
        models = [
            AuditEntryModel(actor_user_id="a", actor_username=actor, action=action, entity_type=entity_type,
                            entity_id=entity_id, result=result, metadata_json=metadata,
                            created_at=datetime(2026, 11, 26, hour, 0))
            for actor, action, entity_type, entity_id, result, metadata, hour in rows
        ]
        setup.add_all(models)
        setup.commit()
        return [model.id for model in models]


@pytest.mark.db
def test_audit_trail_filters_pages_and_reads_one(session, session_factory) -> None:
    ids = _seed(session_factory)
    trail = SqlAlchemyAuditTrail(session)

    page = trail.list(AuditFilters(), limit=2, offset=0)
    assert page.total == 3 and [r.action for r in page.items] == ["video.delete", "queue.job.requeue"]
    assert [r.action for r in trail.list(AuditFilters(), limit=2, offset=2).items] == ["user.update"]
    assert trail.list(AuditFilters(search="boss"), limit=10, offset=0).total == 1
    assert trail.list(AuditFilters(search="job-9"), limit=10, offset=0).total == 1
    assert trail.list(AuditFilters(result="failed"), limit=10, offset=0).items[0].entity_id == "job-9"
    assert trail.list(AuditFilters(entity_type="user", action="user.update"), limit=10, offset=0).total == 1

    record = trail.get(ids[0])
    assert record.metadata == {"changes": {"role": {"before": "user", "after": "admin"}}}
    assert trail.get("missing") is None
