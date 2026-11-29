"""Deliveries in SQL (B-046): one row per kind and subject, replaced in place."""

from datetime import datetime

import pytest

from app.modules.notifications.domain.deliveries import Delivery, DeliveryKind, DeliveryStatus
from app.modules.notifications.infrastructure.repository import SqlAlchemyDeliveryRepository


@pytest.mark.db
def test_a_delivery_is_kept_per_kind_and_subject_and_replaced_in_place(session_factory):
    at = datetime(2026, 11, 29, 12, 0, 0, 123456)
    with session_factory() as session:
        repository = SqlAlchemyDeliveryRepository(session)
        repository.record(Delivery(DeliveryKind.CLIP_READY, "c1", DeliveryStatus.FAILED, "HTTP 500", at))
        repository.record(Delivery(DeliveryKind.CLIP_READY, "c1", DeliveryStatus.SENT, None, at))
        repository.record(Delivery(DeliveryKind.CAROUSEL, "c1", DeliveryStatus.SKIPPED, "empty", at))
        session.commit()

    with session_factory() as session:
        repository = SqlAlchemyDeliveryRepository(session)
        assert repository.find(DeliveryKind.CLIP_READY, "c1") == Delivery(
            DeliveryKind.CLIP_READY, "c1", DeliveryStatus.SENT, None, at
        )
        assert repository.find(DeliveryKind.CAROUSEL, "c1").reason == "empty"
        assert repository.find(DeliveryKind.CLIP_READY, "c2") is None
