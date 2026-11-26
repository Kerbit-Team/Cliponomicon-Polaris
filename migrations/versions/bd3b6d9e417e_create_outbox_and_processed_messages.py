"""create outbox and processed messages

Revision ID: bd3b6d9e417e
Revises: b3c5d7e9f1a2
Create Date: 2026-11-26 18:44:19.340728
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'bd3b6d9e417e'
down_revision: Union[str, None] = 'b3c5d7e9f1a2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('outbox',
    sa.Column('sequence', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), autoincrement=True, nullable=False),
    sa.Column('message_id', sa.String(length=36), nullable=False),
    sa.Column('module', sa.String(length=40), nullable=False),
    sa.Column('message_type', sa.String(length=120), nullable=False),
    sa.Column('subject', sa.String(length=200), nullable=False),
    sa.Column('envelope', sa.JSON(), nullable=False),
    sa.Column('created_at', sa.DateTime(), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
    sa.Column('published_at', sa.DateTime(), nullable=True),
    sa.Column('attempts', sa.Integer(), server_default='0', nullable=False),
    sa.Column('last_error', sa.Text(), nullable=True),
    sa.PrimaryKeyConstraint('sequence'),
    sa.UniqueConstraint('message_id')
    )
    op.create_index(op.f('ix_outbox_module'), 'outbox', ['module'], unique=False)
    op.create_index(op.f('ix_outbox_published_at'), 'outbox', ['published_at'], unique=False)
    op.create_table('processed_messages',
    sa.Column('consumer', sa.String(length=120), nullable=False),
    sa.Column('message_id', sa.String(length=36), nullable=False),
    sa.Column('processed_at', sa.DateTime(), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
    sa.PrimaryKeyConstraint('consumer', 'message_id')
    )
    op.create_index(op.f('ix_processed_messages_processed_at'), 'processed_messages', ['processed_at'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_processed_messages_processed_at'), table_name='processed_messages')
    op.drop_table('processed_messages')
    op.drop_index(op.f('ix_outbox_published_at'), table_name='outbox')
    op.drop_index(op.f('ix_outbox_module'), table_name='outbox')
    op.drop_table('outbox')
