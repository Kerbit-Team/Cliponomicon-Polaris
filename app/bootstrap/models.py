"""Every SQLAlchemy model, registered on ``Base.metadata`` (B-120).

Why it exists:
    Alembic compares the database with ``Base.metadata``, which only holds the
    models that were imported. A module left out looks like a table to drop to
    ``alembic revision --autogenerate``. ``migrations/env.py`` imports this
    module; a test checks that it registers the same tables as the whole app.
"""

import app.modules.access.infrastructure.models  # noqa: F401
import app.modules.accounts.infrastructure.models  # noqa: F401
import app.modules.accounts.infrastructure.sessions  # noqa: F401
import app.modules.backups.infrastructure.models  # noqa: F401
import app.modules.catalog.infrastructure.models  # noqa: F401
import app.modules.clippers.infrastructure.models  # noqa: F401
import app.modules.interactions.infrastructure.models  # noqa: F401
import app.modules.media.infrastructure.models  # noqa: F401
import app.modules.media.infrastructure.worker_events  # noqa: F401
import app.modules.notifications.infrastructure.models  # noqa: F401
import app.modules.orchestration.infrastructure.models  # noqa: F401
import app.modules.settings.infrastructure.models  # noqa: F401
import app.modules.steam.infrastructure.models  # noqa: F401
import app.modules.videos.infrastructure.models  # noqa: F401
import app.shared.infrastructure.audit  # noqa: F401
import app.shared.infrastructure.idempotency  # noqa: F401
import app.shared.infrastructure.messaging.outbox  # noqa: F401
import app.shared.infrastructure.messaging.processed_messages  # noqa: F401
import app.shared.infrastructure.workers.nodes  # noqa: F401
from app.shared.infrastructure.db.base import Base

metadata = Base.metadata
