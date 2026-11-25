"""create settings tables (setting_values, setting_changes)

Revision ID: b3c5d7e9f1a2
Revises: a8b6c4d2e0f1
Create Date: 2026-11-25 00:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql


revision: str = "b3c5d7e9f1a2"
down_revision: Union[str, None] = "a8b6c4d2e0f1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "setting_values",
        sa.Column("section", sa.String(length=100), nullable=False),
        sa.Column("key", sa.String(length=100), nullable=False),
        sa.Column("value", sa.JSON(), nullable=False),
        sa.Column("encrypted", sa.Boolean(), nullable=False),
        sa.Column("updated_by_id", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.PrimaryKeyConstraint("section", "key"),
    )
    op.create_table(
        "setting_changes",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("section", sa.String(length=100), nullable=False),
        sa.Column("key", sa.String(length=100), nullable=False),
        sa.Column("old_value", sa.JSON(), nullable=True),
        sa.Column("new_value", sa.JSON(), nullable=True),
        sa.Column("encrypted", sa.Boolean(), nullable=False),
        sa.Column("changed_by_id", sa.String(length=36), nullable=True),
        sa.Column("changed_by_name", sa.String(length=100), nullable=True),
        sa.Column("restored_from_id", sa.String(length=36), nullable=True),
        sa.Column(
            "changed_at",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_setting_changes_section_changed_at", "setting_changes", ["section", "changed_at"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_setting_changes_section_changed_at", table_name="setting_changes")
    op.drop_table("setting_changes")
    op.drop_table("setting_values")
