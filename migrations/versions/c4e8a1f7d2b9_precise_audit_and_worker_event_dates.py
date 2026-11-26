"""precise audit and worker event dates (B-125)

Revision ID: c4e8a1f7d2b9
Revises: bd3b6d9e417e
Create Date: 2026-11-26 20:00:00.000000

``created_at`` of ``admin_audit_entries`` and ``worker_events`` get
microseconds in MySQL and MariaDB, so rows of the same second keep their
order. The value now comes from the code, so the database default goes away.
Rows already saved keep their whole seconds.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql


revision: str = "c4e8a1f7d2b9"
down_revision: Union[str, None] = "bd3b6d9e417e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ("admin_audit_entries", "worker_events")
PRECISE = sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql", "mariadb")


def upgrade() -> None:
    for table in TABLES:
        with op.batch_alter_table(table) as batch:
            batch.alter_column(
                "created_at",
                existing_type=sa.DateTime(),
                type_=PRECISE,
                existing_nullable=False,
                server_default=None,
                existing_server_default=sa.text("CURRENT_TIMESTAMP"),
            )


def downgrade() -> None:
    for table in TABLES:
        with op.batch_alter_table(table) as batch:
            batch.alter_column(
                "created_at",
                existing_type=PRECISE,
                type_=sa.DateTime(),
                existing_nullable=False,
                server_default=sa.text("CURRENT_TIMESTAMP"),
            )
