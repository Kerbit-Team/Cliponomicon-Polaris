"""create schedules

Revision ID: 4f75a3ce6747
Revises: e9fbcae40717
Create Date: 2026-11-26 21:59:54.805854
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


revision: str = '4f75a3ce6747'
down_revision: Union[str, None] = 'e9fbcae40717'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('schedules',
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('cron', sa.String(length=120), nullable=False),
    sa.Column('missed', sa.String(length=20), nullable=False),
    sa.Column('next_run_at', sa.DateTime().with_variant(mysql.DATETIME(fsp=6), 'mariadb').with_variant(mysql.DATETIME(fsp=6), 'mysql'), nullable=True),
    sa.Column('last_run_at', sa.DateTime().with_variant(mysql.DATETIME(fsp=6), 'mariadb').with_variant(mysql.DATETIME(fsp=6), 'mysql'), nullable=True),
    sa.Column('last_flow_id', sa.String(length=36), nullable=True),
    sa.Column('updated_at', sa.DateTime().with_variant(mysql.DATETIME(fsp=6), 'mariadb').with_variant(mysql.DATETIME(fsp=6), 'mysql'), nullable=False),
    sa.PrimaryKeyConstraint('name')
    )


def downgrade() -> None:
    op.drop_table('schedules')
