import pytest

from app.shared.infrastructure.locks.mysql import MAX_LOCK_NAME, mysql_lock_name
from app.shared.wiring import UnsupportedDatabaseError, get_distributed_lock
from tests.fakes import FakeDistributedLock
from tests.shared.lock_contract import check_distributed_lock_contract


@pytest.mark.unit
def test_the_fake_meets_the_lock_contract() -> None:
    database: dict = {}
    check_distributed_lock_contract(lambda: FakeDistributedLock(database), lambda handle: handle.lose())


@pytest.mark.unit
def test_mysql_lock_names_are_prefixed_and_fit() -> None:
    assert mysql_lock_name("outbox-relay") == "cliponomicon:outbox-relay"
    long_a, long_b = mysql_lock_name("x" * 100 + "a"), mysql_lock_name("x" * 100 + "b")
    assert len(long_a) == MAX_LOCK_NAME and long_a.startswith("cliponomicon:xxx")
    assert long_a != long_b


@pytest.mark.unit
def test_the_wiring_picks_mysql_and_refuses_engines_without_an_adapter() -> None:
    from app.shared.infrastructure.locks.mysql import MySqlDistributedLock

    assert isinstance(get_distributed_lock("mysql+pymysql://user:pass@db.example.com/app"), MySqlDistributedLock)
    for url in ("postgresql://user:pass@db.example.com/app", "sqlite+pysqlite:///:memory:"):
        with pytest.raises(UnsupportedDatabaseError, match="B-096"):
            get_distributed_lock(url)
