"""create auth_sessions

Revision ID: c3e8f1a2b4d6
Revises: b7d41e2c9a10
Create Date: 2026-11-28 12:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


revision: str = 'c3e8f1a2b4d6'
down_revision: Union[str, None] = 'b7d41e2c9a10'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _precise() -> sa.types.TypeEngine:
    return sa.DateTime().with_variant(mysql.DATETIME(fsp=6), 'mariadb').with_variant(mysql.DATETIME(fsp=6), 'mysql')


def upgrade() -> None:
    op.create_table('auth_sessions',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('user_id', sa.String(length=36), nullable=False),
    sa.Column('user_agent', sa.String(length=255), nullable=True),
    sa.Column('remember', sa.Boolean(), nullable=False),
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('created_at', _precise(), nullable=False),
    sa.Column('last_used_at', _precise(), nullable=False),
    sa.Column('expires_at', _precise(), nullable=False),
    sa.Column('absolute_expires_at', _precise(), nullable=False),
    sa.Column('revoked_at', _precise(), nullable=True),
    sa.Column('revoked_reason', sa.String(length=32), nullable=True),
    sa.Column('previous_token_hash', sa.String(length=64), nullable=True),
    sa.Column('rotated_at', _precise(), nullable=True),
    sa.Column('exchange_until', _precise(), nullable=True),
    sa.Column('exchange_code_hash', sa.String(length=64), nullable=True),
    sa.Column('client', sa.String(length=16), server_default='api', nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_auth_sessions_user_id'), 'auth_sessions', ['user_id'], unique=False)
    op.create_index(op.f('ix_auth_sessions_expires_at'), 'auth_sessions', ['expires_at'], unique=False)


def downgrade() -> None:
    # Only the table: its indexes go with it, and MySQL refuses to drop the user_id
    # index first because the foreign key uses it.
    op.drop_table('auth_sessions')
