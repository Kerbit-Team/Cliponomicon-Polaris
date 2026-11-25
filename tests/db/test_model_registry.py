import subprocess
import sys

import pytest


@pytest.mark.db
def test_model_registry_has_every_table_of_the_app() -> None:
    """``app.bootstrap.models`` alone (what Alembic imports) must register what the whole app does."""
    script = (
        "import {module}; from app.shared.infrastructure.db.base import Base; "
        "print(','.join(sorted(Base.metadata.tables)))"
    )

    def tables(module: str) -> set[str]:
        # A fresh interpreter, so models imported by other tests do not count.
        output = subprocess.run(
            [sys.executable, "-c", script.format(module=module)], capture_output=True, text=True, check=True
        ).stdout
        return set(output.strip().splitlines()[-1].split(","))

    registry = tables("app.bootstrap.models")
    assert tables("app.bootstrap.app_factory") <= registry
    assert {"setting_values", "setting_changes", "admin_audit_entries", "idempotency_records"} <= registry
