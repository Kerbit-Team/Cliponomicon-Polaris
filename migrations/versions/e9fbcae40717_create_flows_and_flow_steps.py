"""create flows and flow steps

Revision ID: e9fbcae40717
Revises: c4e8a1f7d2b9
Create Date: 2026-11-26 21:08:24.677790
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


revision: str = 'e9fbcae40717'
down_revision: Union[str, None] = 'c4e8a1f7d2b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('flows',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('flow_type', sa.String(length=80), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('correlation_id', sa.String(length=80), nullable=False),
    sa.Column('trigger_message_id', sa.String(length=36), nullable=True),
    sa.Column('context', sa.JSON(), nullable=False),
    sa.Column('created_at', sa.DateTime().with_variant(mysql.DATETIME(fsp=6), 'mariadb').with_variant(mysql.DATETIME(fsp=6), 'mysql'), nullable=False),
    sa.Column('updated_at', sa.DateTime().with_variant(mysql.DATETIME(fsp=6), 'mariadb').with_variant(mysql.DATETIME(fsp=6), 'mysql'), nullable=False),
    sa.Column('finished_at', sa.DateTime().with_variant(mysql.DATETIME(fsp=6), 'mariadb').with_variant(mysql.DATETIME(fsp=6), 'mysql'), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_flows_correlation_id'), 'flows', ['correlation_id'], unique=False)
    op.create_index(op.f('ix_flows_created_at'), 'flows', ['created_at'], unique=False)
    op.create_index(op.f('ix_flows_finished_at'), 'flows', ['finished_at'], unique=False)
    op.create_index(op.f('ix_flows_flow_type'), 'flows', ['flow_type'], unique=False)
    op.create_index(op.f('ix_flows_status'), 'flows', ['status'], unique=False)
    op.create_table('flow_steps',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('flow_id', sa.String(length=36), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('job_id', sa.String(length=36), nullable=True),
    sa.Column('next_attempt_at', sa.DateTime().with_variant(mysql.DATETIME(fsp=6), 'mariadb').with_variant(mysql.DATETIME(fsp=6), 'mysql'), nullable=True),
    sa.Column('dispatched_at', sa.DateTime().with_variant(mysql.DATETIME(fsp=6), 'mariadb').with_variant(mysql.DATETIME(fsp=6), 'mysql'), nullable=True),
    sa.Column('finished_at', sa.DateTime().with_variant(mysql.DATETIME(fsp=6), 'mariadb').with_variant(mysql.DATETIME(fsp=6), 'mysql'), nullable=True),
    sa.Column('last_error', sa.Text(), nullable=True),
    sa.ForeignKeyConstraint(['flow_id'], ['flows.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('job_id')
    )
    op.create_index(op.f('ix_flow_steps_dispatched_at'), 'flow_steps', ['dispatched_at'], unique=False)
    op.create_index(op.f('ix_flow_steps_flow_id'), 'flow_steps', ['flow_id'], unique=False)
    op.create_index(op.f('ix_flow_steps_next_attempt_at'), 'flow_steps', ['next_attempt_at'], unique=False)
    op.create_index(op.f('ix_flow_steps_status'), 'flow_steps', ['status'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_flow_steps_status'), table_name='flow_steps')
    op.drop_index(op.f('ix_flow_steps_next_attempt_at'), table_name='flow_steps')
    op.drop_index(op.f('ix_flow_steps_flow_id'), table_name='flow_steps')
    op.drop_index(op.f('ix_flow_steps_dispatched_at'), table_name='flow_steps')
    op.drop_table('flow_steps')
    op.drop_index(op.f('ix_flows_status'), table_name='flows')
    op.drop_index(op.f('ix_flows_flow_type'), table_name='flows')
    op.drop_index(op.f('ix_flows_finished_at'), table_name='flows')
    op.drop_index(op.f('ix_flows_created_at'), table_name='flows')
    op.drop_index(op.f('ix_flows_correlation_id'), table_name='flows')
    op.drop_table('flows')
