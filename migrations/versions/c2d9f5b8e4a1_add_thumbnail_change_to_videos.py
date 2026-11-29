"""add thumbnail change columns to videos

Revision ID: c2d9f5b8e4a1
Revises: b7e1c4a9d2f5
Create Date: 2026-11-29 22:00:00.000000

A thumbnail change (B-074, decision 36): its state, its error, the last request and a version for the URL.
Existing clips start «ready» at version 0.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c2d9f5b8e4a1'
down_revision: Union[str, None] = 'b7e1c4a9d2f5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("videos", sa.Column("thumbnail_status", sa.String(16), nullable=False, server_default="ready"))
    op.add_column("videos", sa.Column("thumbnail_error", sa.String(255), nullable=True))
    op.add_column("videos", sa.Column("thumbnail_request_id", sa.String(36), nullable=True))
    op.add_column("videos", sa.Column("thumbnail_version", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    op.drop_column("videos", "thumbnail_version")
    op.drop_column("videos", "thumbnail_request_id")
    op.drop_column("videos", "thumbnail_error")
    op.drop_column("videos", "thumbnail_status")
