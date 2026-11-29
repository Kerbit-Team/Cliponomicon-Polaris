"""videos.is_registered_only becomes an access rule

Revision ID: e8b3d6f2a9c1
Revises: d5a7c2e9f1b4
Create Date: 2026-11-28 23:00:00.000000

Each clip with ``is_registered_only`` gets the rule «anonymous, block, view, this clip»
(decision 27a), and the column goes. The downgrade brings the column back from those rules
and deletes them.
"""

from datetime import datetime, timezone
from typing import Sequence, Union
from uuid import uuid4

from alembic import op
import sqlalchemy as sa


revision: str = 'e8b3d6f2a9c1'
down_revision: Union[str, None] = 'd5a7c2e9f1b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_RULE = {"subject_type": "anonymous", "subject_id": "", "effect": "block", "action": "view", "scope_type": "clip"}
_rules = sa.table(
    "access_rules",
    *(sa.column(name, sa.String) for name in ("id", "subject_type", "subject_id", "effect", "action", "scope_type", "scope_id", "created_by")),
    sa.column("created_at", sa.DateTime),
)


def upgrade() -> None:
    connection = op.get_bind()
    clips = connection.execute(sa.text("SELECT id FROM videos WHERE is_registered_only = :yes"), {"yes": True}).scalars().all()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if clips:
        op.bulk_insert(
            _rules,
            [{"id": str(uuid4()), **_RULE, "scope_id": clip_id, "created_by": None, "created_at": now} for clip_id in clips],
        )
    op.drop_column("videos", "is_registered_only")


def downgrade() -> None:
    op.add_column("videos", sa.Column("is_registered_only", sa.Boolean(), server_default="0", nullable=False))
    condition = " AND ".join(f"{name} = :{name}" for name in _RULE)
    connection = op.get_bind()
    connection.execute(
        sa.text(f"UPDATE videos SET is_registered_only = :yes WHERE id IN (SELECT scope_id FROM access_rules WHERE {condition})"),
        {"yes": True, **_RULE},
    )
    connection.execute(sa.text(f"DELETE FROM access_rules WHERE {condition}"), _RULE)
