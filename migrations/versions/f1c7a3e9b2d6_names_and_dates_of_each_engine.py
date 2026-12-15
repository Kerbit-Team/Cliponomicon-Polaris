"""names and searches of PostgreSQL, and the settings history of MariaDB (B-096)

Revision ID: f1c7a3e9b2d6
Revises: d8f3b1a6c9e2
Create Date: 2026-12-15 20:00:00.000000

MySQL does not change. PostgreSQL gets what MySQL and MariaDB already do: the
collation ``polaris_names`` makes «Ana», «ana» and «Aná» the same name, also in the unique
indexes, and the extension ``unaccent`` is used by the text searches. The user
of ``DATABASE_URL`` needs CREATE on the database to add the extension. MariaDB
gets the microseconds that ``setting_changes.changed_at`` only had in MySQL.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql


revision: str = "f1c7a3e9b2d6"
down_revision: Union[str, None] = "d8f3b1a6c9e2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NAMES = (("users", "username"), ("video_categories", "name"), ("video_tags", "name"), ("backup_destinations", "name"))


def _engine() -> str:
    return op.get_context().dialect.name


def _alter_changed_at(old: sa.types.TypeEngine, new: sa.types.TypeEngine) -> None:
    op.alter_column("setting_changes", "changed_at", existing_type=old, type_=new, existing_nullable=False)


def upgrade() -> None:
    if _engine() == "mariadb":
        _alter_changed_at(sa.DateTime(), mysql.DATETIME(fsp=6))
    if _engine() != "postgresql":
        return
    op.execute("CREATE EXTENSION IF NOT EXISTS unaccent")
    op.execute("CREATE COLLATION polaris_names (provider = icu, locale = 'und-u-ks-level1', deterministic = false)")
    for table, column in NAMES:
        op.alter_column(
            table, column, existing_type=sa.String(100), type_=sa.String(100, collation="polaris_names"), existing_nullable=False
        )


def downgrade() -> None:
    if _engine() == "mariadb":
        _alter_changed_at(mysql.DATETIME(fsp=6), sa.DateTime())
    if _engine() != "postgresql":
        return
    for table, column in NAMES:
        op.alter_column(
            table, column, existing_type=sa.String(100, collation="polaris_names"), type_=sa.String(100, collation="default"),
            existing_nullable=False,
        )
    op.execute("DROP COLLATION polaris_names")
    op.execute("DROP EXTENSION IF EXISTS unaccent")
