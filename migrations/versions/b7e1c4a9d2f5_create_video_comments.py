"""create video_comments

Revision ID: b7e1c4a9d2f5
Revises: a4d8e2f6c1b3
Create Date: 2026-11-29 20:00:00.000000

Comments on a clip (B-071, decision 34): linear, with ``parent_id`` ready but unused.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


revision: str = 'b7e1c4a9d2f5'
down_revision: Union[str, None] = 'a4d8e2f6c1b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_PRECISE = sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql", "mariadb")


def upgrade() -> None:
    op.create_table(
        "video_comments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("video_id", sa.String(36), sa.ForeignKey("videos.id", ondelete="CASCADE"), nullable=False),
        sa.Column("author_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("parent_id", sa.String(36), sa.ForeignKey("video_comments.id", ondelete="CASCADE"), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("created_at", _PRECISE, nullable=False),
        sa.Column("edited_at", _PRECISE, nullable=True),
        sa.Column("deleted_at", _PRECISE, nullable=True),
        sa.Column("deleted_by", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    )
    op.create_index("ix_video_comments_video_id", "video_comments", ["video_id"])
    op.create_index("ix_video_comments_author_id", "video_comments", ["author_id"])
    op.create_index("ix_video_comments_created_at", "video_comments", ["created_at"])


def downgrade() -> None:
    # The indexes go with the table; MySQL refuses to drop one a foreign key still uses.
    op.drop_table("video_comments")
