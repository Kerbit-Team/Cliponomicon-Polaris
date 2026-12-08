"""flow step alive_at

Revision ID: b3e8f1c6a2d4
Revises: 099be87a6a11
Create Date: 2026-12-02 10:00:00.000000

When a long job last said «still on it» (B-080, phase B): the orchestrator's silence limit counts from it.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


revision: str = 'b3e8f1c6a2d4'
down_revision: Union[str, None] = '099be87a6a11'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_PRECISE = sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql", "mariadb")


def upgrade() -> None:
    op.add_column("flow_steps", sa.Column("alive_at", _PRECISE, nullable=True))


def downgrade() -> None:
    op.drop_column("flow_steps", "alive_at")
