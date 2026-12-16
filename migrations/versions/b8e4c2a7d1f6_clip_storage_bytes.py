"""how much disk each clip takes (B-077)

Revision ID: b8e4c2a7d1f6
Revises: a3d9f5c1e7b4
Create Date: 2026-12-15 23:30:00.000000

Empty for the clips that already exist: ``app media measure-files`` fills it,
because a migration cannot read the files.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "b8e4c2a7d1f6"
down_revision: Union[str, None] = "a3d9f5c1e7b4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("videos", sa.Column("storage_bytes", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("videos", "storage_bytes")
