"""images over 64 KB in MySQL and MariaDB

Revision ID: a3d9f5c1e7b4
Revises: f1c7a3e9b2d6
Create Date: 2026-12-15 23:00:00.000000

A ``BLOB`` keeps 65535 bytes, and an avatar may have 2 MB: ``MEDIUMBLOB`` keeps
16 MB. PostgreSQL does not change. Going down fails, without cutting any image,
if one of them no longer fits.
"""

from typing import Sequence, Union

from alembic import op
from sqlalchemy.dialects import mysql


revision: str = "a3d9f5c1e7b4"
down_revision: Union[str, None] = "f1c7a3e9b2d6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

IMAGES = (
    ("users", ("avatar_image",)),
    ("video_categories", ("thumbnail_vertical_image", "thumbnail_horizontal_image")),
)


def _alter_images(old: type, new: type) -> None:
    if op.get_context().dialect.name not in ("mysql", "mariadb"):
        return
    for table, columns in IMAGES:
        for column in columns:
            op.alter_column(table, column, existing_type=old(), type_=new(), existing_nullable=True)


def upgrade() -> None:
    _alter_images(mysql.BLOB, mysql.MEDIUMBLOB)


def downgrade() -> None:
    _alter_images(mysql.MEDIUMBLOB, mysql.BLOB)
