from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.notifications.domain.deliveries import Delivery, DeliveryKind, DeliveryStatus
from app.modules.notifications.domain.ports import DeliveryRepository
from app.modules.notifications.infrastructure.models import NotificationDeliveryModel
from app.shared.infrastructure.db.unit_of_work import flush_changes


class SqlAlchemyDeliveryRepository(DeliveryRepository):
    def __init__(self, session: Session) -> None:
        self.session = session

    def _model(self, kind: DeliveryKind, subject: str) -> NotificationDeliveryModel | None:
        return self.session.scalar(
            select(NotificationDeliveryModel).where(
                NotificationDeliveryModel.kind == kind.value, NotificationDeliveryModel.subject == subject
            )
        )

    def find(self, kind: DeliveryKind, subject: str) -> Delivery | None:
        model = self._model(kind, subject)
        if model is None:
            return None
        return Delivery(
            DeliveryKind(model.kind), model.subject, DeliveryStatus(model.status), model.reason, model.created_at
        )

    def record(self, delivery: Delivery) -> None:
        model = self._model(delivery.kind, delivery.subject)
        if model is None:
            model = NotificationDeliveryModel(kind=delivery.kind.value, subject=delivery.subject)
            self.session.add(model)
        model.status, model.reason, model.created_at = delivery.status.value, delivery.reason, delivery.created_at
        flush_changes(self.session)
