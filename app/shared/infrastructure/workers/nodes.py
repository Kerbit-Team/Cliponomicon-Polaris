"""The ``worker_nodes`` table: one row per supervisor, written by its heartbeat (B-088)."""

from datetime import datetime

from sqlalchemy import Float, Integer, String, delete, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.shared.domain.workers import NodeBeat, WorkerNode, WorkerNodes
from app.shared.infrastructure.db.base import Base
from app.shared.infrastructure.db.types import PreciseDateTime
from app.shared.infrastructure.db.unit_of_work import flush_changes


class WorkerNodeModel(Base):
    __tablename__ = "worker_nodes"

    node: Mapped[str] = mapped_column(String(80), primary_key=True)
    hostname: Mapped[str] = mapped_column(String(255), nullable=False)
    started_at: Mapped[datetime] = mapped_column(PreciseDateTime, nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(PreciseDateTime, nullable=False, index=True)
    stopped_at: Mapped[datetime | None] = mapped_column(PreciseDateTime, nullable=True)
    processes: Mapped[int] = mapped_column(Integer, nullable=False)
    busy: Mapped[int] = mapped_column(Integer, nullable=False)
    max_processes: Mapped[int] = mapped_column(Integer, nullable=False)
    memory_percent: Mapped[float | None] = mapped_column(Float, nullable=True)


class SqlAlchemyWorkerNodes(WorkerNodes):
    def __init__(self, session: Session) -> None:
        self.session = session

    def save(self, beat: NodeBeat) -> None:
        row = self.session.get(WorkerNodeModel, beat.node)
        if row is None:
            row = WorkerNodeModel(node=beat.node)
            self.session.add(row)
        row.hostname = beat.hostname
        row.started_at = beat.started_at
        row.last_seen_at = beat.at
        row.stopped_at = beat.at if beat.stopped else None
        row.processes = beat.processes
        row.busy = beat.busy
        row.max_processes = beat.max_processes
        row.memory_percent = beat.memory_percent
        flush_changes(self.session)

    def forget_before(self, moment: datetime) -> int:
        result = self.session.execute(delete(WorkerNodeModel).where(WorkerNodeModel.last_seen_at < moment))
        flush_changes(self.session)
        return result.rowcount or 0

    def list(self) -> list[WorkerNode]:
        rows = self.session.scalars(select(WorkerNodeModel).order_by(WorkerNodeModel.started_at.desc()))
        return [
            WorkerNode(
                node=row.node,
                hostname=row.hostname,
                started_at=row.started_at,
                last_seen_at=row.last_seen_at,
                stopped=row.stopped_at is not None,
                processes=row.processes,
                busy=row.busy,
                max_processes=row.max_processes,
                memory_percent=row.memory_percent,
            )
            for row in rows
        ]
