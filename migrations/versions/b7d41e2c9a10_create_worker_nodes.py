"""create worker_nodes

Revision ID: b7d41e2c9a10
Revises: 4f75a3ce6747
Create Date: 2026-11-27 12:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


revision: str = 'b7d41e2c9a10'
down_revision: Union[str, None] = '4f75a3ce6747'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _precise() -> sa.types.TypeEngine:
    return sa.DateTime().with_variant(mysql.DATETIME(fsp=6), 'mariadb').with_variant(mysql.DATETIME(fsp=6), 'mysql')


def upgrade() -> None:
    op.create_table('worker_nodes',
    sa.Column('node', sa.String(length=80), nullable=False),
    sa.Column('hostname', sa.String(length=255), nullable=False),
    sa.Column('started_at', _precise(), nullable=False),
    sa.Column('last_seen_at', _precise(), nullable=False),
    sa.Column('stopped_at', _precise(), nullable=True),
    sa.Column('processes', sa.Integer(), nullable=False),
    sa.Column('busy', sa.Integer(), nullable=False),
    sa.Column('max_processes', sa.Integer(), nullable=False),
    sa.Column('memory_percent', sa.Float(), nullable=True),
    sa.PrimaryKeyConstraint('node')
    )
    op.create_index(op.f('ix_worker_nodes_last_seen_at'), 'worker_nodes', ['last_seen_at'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_worker_nodes_last_seen_at'), table_name='worker_nodes')
    op.drop_table('worker_nodes')
