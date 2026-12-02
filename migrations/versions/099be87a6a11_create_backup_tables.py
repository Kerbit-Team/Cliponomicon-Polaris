"""create backup tables

Revision ID: 099be87a6a11
Revises: e7b4d2a9c6f3
Create Date: 2026-12-01 21:27:23.236975

The backup destinations and the record of copies (B-080, decision 38a). No foreign key from a copy
to its destination: a copy keeps its absolute path and outlives a deleted destination.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


revision: str = '099be87a6a11'
down_revision: Union[str, None] = 'e7b4d2a9c6f3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_PRECISE = sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql", "mariadb")


def upgrade() -> None:
    op.create_table(
        "backup_destinations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("folder", sa.String(500), nullable=False),
        sa.Column("for_database", sa.Boolean(), nullable=False),
        sa.Column("for_videos", sa.Boolean(), nullable=False),
        sa.Column("checked_at", _PRECISE, nullable=True),
        sa.Column("check_error", sa.String(255), nullable=True),
        sa.UniqueConstraint("name"),
    )
    op.create_table(
        "backup_copies",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("destination_id", sa.String(36), nullable=False),
        sa.Column("destination_name", sa.String(100), nullable=False),
        sa.Column("path", sa.String(1000), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("started_at", _PRECISE, nullable=False),
        sa.Column("finished_at", _PRECISE, nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("checksum", sa.String(64), nullable=True),
        sa.Column("error", sa.String(500), nullable=True),
        sa.Column("paired_id", sa.String(36), nullable=True),
    )
    op.create_index(op.f("ix_backup_copies_kind"), "backup_copies", ["kind"])
    op.create_index(op.f("ix_backup_copies_paired_id"), "backup_copies", ["paired_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_backup_copies_paired_id"), table_name="backup_copies")
    op.drop_index(op.f("ix_backup_copies_kind"), table_name="backup_copies")
    op.drop_table("backup_copies")
    op.drop_table("backup_destinations")
