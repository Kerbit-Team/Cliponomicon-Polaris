"""create clipper_profiles

Revision ID: d5a8c3e1f7b2
Revises: c2d9f5b8e4a1
Create Date: 2026-11-29 23:00:00.000000

Clipper profiles (B-073, decision 35): a projection of each user's public, ready clips. Starts empty; the first
nightly rebuild fills it for the clips that already exist, or «Ejecutar ahora» on the task
``clippers.profiles.rebuild`` in the backoffice.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd5a8c3e1f7b2'
down_revision: Union[str, None] = 'c2d9f5b8e4a1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "clipper_profiles",
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("username", sa.String(100), nullable=False),
        sa.Column("display_name", sa.String(120), nullable=True),
        sa.Column("clip_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("star_category_id", sa.String(36), nullable=True),
        sa.Column("star_clip_id", sa.String(36), nullable=True),
        sa.Column("last_clip_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_clipper_profiles_listing", "clipper_profiles", ["clip_count", "username"])


def downgrade() -> None:
    op.drop_table("clipper_profiles")
