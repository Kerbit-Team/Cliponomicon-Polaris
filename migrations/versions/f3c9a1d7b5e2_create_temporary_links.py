"""create temporary_links

Revision ID: f3c9a1d7b5e2
Revises: e8b3d6f2a9c1
Create Date: 2026-11-29 12:00:00.000000

The temporary links of decision 28 (B-069). Only the hash of each code is kept.
No foreign keys, like ``access_rules``: the clip and the creator belong to other modules.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


revision: str = 'f3c9a1d7b5e2'
down_revision: Union[str, None] = 'e8b3d6f2a9c1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_PRECISE = sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql", "mariadb")


def upgrade() -> None:
    op.create_table(
        "temporary_links",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("clip_id", sa.String(36), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("code_prefix", sa.String(8), nullable=False),
        sa.Column("audience", sa.String(16), nullable=False),
        sa.Column("actions", sa.String(64), nullable=False),
        sa.Column("expires_at", _PRECISE, nullable=False),
        sa.Column("revoked_at", _PRECISE, nullable=True),
        sa.Column("created_by", sa.String(36), nullable=False),
        sa.Column("created_at", _PRECISE, nullable=False),
        sa.Column("uses", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_used_at", _PRECISE, nullable=True),
        sa.UniqueConstraint("code_hash", name="uq_temporary_links_code_hash"),
    )
    op.create_index("ix_temporary_links_clip_id", "temporary_links", ["clip_id"])
    op.create_index("ix_temporary_links_created_by", "temporary_links", ["created_by"])


def downgrade() -> None:
    op.drop_index("ix_temporary_links_created_by", table_name="temporary_links")
    op.drop_index("ix_temporary_links_clip_id", table_name="temporary_links")
    op.drop_table("temporary_links")
