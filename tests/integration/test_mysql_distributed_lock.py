import os

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from app.shared.infrastructure.locks.mysql import MySqlDistributedLock
from tests.shared.lock_contract import check_distributed_lock_contract


@pytest.mark.integration
def test_mysql_lock_meets_the_contract() -> None:
    url = os.getenv("MYSQL_INTEGRATION_URL")
    if not url:
        pytest.skip("Set MYSQL_INTEGRATION_URL to run MySQL integration tests")
    admin = create_engine(url, poolclass=NullPool)

    def kill_holder(handle) -> None:
        # Another connection kills the holder's one, as if its process had died.
        holder_id = handle._connection.execute(text("SELECT CONNECTION_ID()")).scalar()
        with admin.connect() as connection:
            connection.execute(text(f"KILL CONNECTION {int(holder_id)}"))

    check_distributed_lock_contract(lambda: MySqlDistributedLock(url), kill_holder)
