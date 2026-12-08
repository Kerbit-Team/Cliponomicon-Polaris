from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.shared.infrastructure.db.base import Base
from app.shared.infrastructure.db.types import PreciseDateTime, utc_now


class FlowModel(Base):
    __tablename__ = "flows"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    flow_type: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    correlation_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    trigger_message_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    context: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(PreciseDateTime, nullable=False, default=utc_now, index=True)
    updated_at: Mapped[datetime] = mapped_column(PreciseDateTime, nullable=False, default=utc_now)
    finished_at: Mapped[datetime | None] = mapped_column(PreciseDateTime, nullable=True, index=True)

    steps: Mapped[list["FlowStepModel"]] = relationship(
        back_populates="flow", cascade="all, delete-orphan", order_by="FlowStepModel.position", lazy="selectin"
    )


class FlowStepModel(Base):
    __tablename__ = "flow_steps"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    flow_id: Mapped[str] = mapped_column(ForeignKey("flows.id", ondelete="CASCADE"), nullable=False, index=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    job_id: Mapped[str | None] = mapped_column(String(36), nullable=True, unique=True)
    next_attempt_at: Mapped[datetime | None] = mapped_column(PreciseDateTime, nullable=True, index=True)
    dispatched_at: Mapped[datetime | None] = mapped_column(PreciseDateTime, nullable=True, index=True)
    alive_at: Mapped[datetime | None] = mapped_column(PreciseDateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(PreciseDateTime, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    flow: Mapped[FlowModel] = relationship(back_populates="steps")


class ScheduleModel(Base):
    __tablename__ = "schedules"

    name: Mapped[str] = mapped_column(String(80), primary_key=True)
    cron: Mapped[str] = mapped_column(String(120), nullable=False)
    missed: Mapped[str] = mapped_column(String(20), nullable=False)
    next_run_at: Mapped[datetime | None] = mapped_column(PreciseDateTime, nullable=True)
    last_run_at: Mapped[datetime | None] = mapped_column(PreciseDateTime, nullable=True)
    last_flow_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(PreciseDateTime, nullable=False, default=utc_now, onupdate=utc_now)
