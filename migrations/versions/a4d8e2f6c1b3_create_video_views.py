"""create video_views

Revision ID: a4d8e2f6c1b3
Revises: f3c9a1d7b5e2
Create Date: 2026-11-29 18:00:00.000000

Seen and not seen (B-070, decision 33): one row per user and clip, deleted with either.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


revision: str = 'a4d8e2f6c1b3'
down_revision: Union[str, None] = 'f3c9a1d7b5e2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_PRECISE = sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql", "mariadb")


def upgrade() -> None:
    op.create_table(
        "video_views",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("video_id", sa.String(36), sa.ForeignKey("videos.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("seen", sa.Boolean(), nullable=False),
        sa.Column("seen_at", _PRECISE, nullable=True),
        sa.Column("first_seen_at", _PRECISE, nullable=True),
        sa.Column("last_seen_at", _PRECISE, nullable=True),
        sa.Column("view_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_origin", sa.String(16), nullable=True),
        sa.Column("last_device", sa.String(50), nullable=True),
        sa.UniqueConstraint("video_id", "user_id", name="uq_video_views_video_user"),
    )
    op.create_index("ix_video_views_video_id", "video_views", ["video_id"])
    op.create_index("ix_video_views_user_id", "video_views", ["user_id"])


def downgrade() -> None:
    # The indexes go with the table; MySQL refuses to drop one a foreign key still uses.
    op.drop_table("video_views")
