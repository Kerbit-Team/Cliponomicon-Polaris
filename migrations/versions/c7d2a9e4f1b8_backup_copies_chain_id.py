"""backup copies chain_id

Revision ID: c7d2a9e4f1b8
Revises: b3e8f1c6a2d4
Create Date: 2026-12-02 10:05:00.000000

The chain of a videos copy: a full copy (its own id) and its incrementals (B-080, phase B).
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c7d2a9e4f1b8'
down_revision: Union[str, None] = 'b3e8f1c6a2d4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("backup_copies", sa.Column("chain_id", sa.String(36), nullable=True))
    op.create_index(op.f("ix_backup_copies_chain_id"), "backup_copies", ["chain_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_backup_copies_chain_id"), table_name="backup_copies")
    op.drop_column("backup_copies", "chain_id")
