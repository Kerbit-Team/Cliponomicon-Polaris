"""drop worker events (B-134)

Revision ID: d8f3b1a6c9e2
Revises: c7d2a9e4f1b8
Create Date: 2026-12-15 10:00:00.000000

Nothing writes ``worker_events`` since the RQ worker left (step 1.8b). Its rows
are lost: the downgrade creates the table again, empty.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql


revision: str = "d8f3b1a6c9e2"
down_revision: Union[str, None] = "c7d2a9e4f1b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

PRECISE = sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql", "mariadb")


def upgrade() -> None:
    op.drop_table("worker_events")


def downgrade() -> None:
    op.create_table(
        "worker_events",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("event_type", sa.String(length=120), nullable=False),
        sa.Column("level", sa.String(length=20), server_default="info", nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("video_id", sa.String(length=36), nullable=True),
        sa.Column("job_id", sa.String(length=255), nullable=True),
        sa.Column("worker_name", sa.String(length=120), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=True),
        sa.Column("created_at", PRECISE, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_worker_events_event_type", "worker_events", ["event_type"])
    op.create_index("ix_worker_events_video_id", "worker_events", ["video_id"])
    op.create_index("ix_worker_events_job_id", "worker_events", ["job_id"])
    op.create_index("ix_worker_events_created_at", "worker_events", ["created_at"])
