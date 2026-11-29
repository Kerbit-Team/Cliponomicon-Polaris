"""create notification_deliveries

Revision ID: e7b4d2a9c6f3
Revises: d5a8c3e1f7b2
Create Date: 2026-11-30 10:00:00.000000

One Discord notice per clip, or per carousel day (B-046, B-079). Clips announced before it are not in it: a clip
processed again after the update may be announced once more.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


revision: str = 'e7b4d2a9c6f3'
down_revision: Union[str, None] = 'd5a8c3e1f7b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_PRECISE = sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql", "mariadb")


def upgrade() -> None:
    op.create_table(
        "notification_deliveries",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("subject", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(255), nullable=True),
        sa.Column("created_at", _PRECISE, nullable=False),
        sa.UniqueConstraint("kind", "subject", name="uq_notification_deliveries_kind_subject"),
    )


def downgrade() -> None:
    op.drop_table("notification_deliveries")
