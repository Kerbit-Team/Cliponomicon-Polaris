import pytest

from app.shared.infrastructure.locks.mysql import MAX_LOCK_NAME, mysql_lock_name
from app.shared.infrastructure.locks.postgres import postgres_lock_key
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
def test_the_wiring_picks_the_lock_of_the_engine_and_refuses_one_without_it() -> None:
    from app.shared.infrastructure.locks.mysql import MySqlDistributedLock
    from app.shared.infrastructure.locks.postgres import PostgresDistributedLock

    for scheme, adapter in (
        ("mysql+pymysql", MySqlDistributedLock),
        ("mariadb+pymysql", MySqlDistributedLock),
        ("postgresql+psycopg", PostgresDistributedLock),
    ):
        assert isinstance(get_distributed_lock(f"{scheme}://user:pass@db.example.com/app"), adapter)
    with pytest.raises(UnsupportedDatabaseError, match="sqlite"):
        get_distributed_lock("sqlite+pysqlite:///:memory:")


@pytest.mark.unit
def test_postgres_lock_keys_are_stable_and_fit_in_64_bits_with_sign() -> None:
    keys = [postgres_lock_key(f"lock-{n}") for n in range(50)]
    assert len(set(keys)) == 50 and all(-(2**63) <= key < 2**63 for key in keys)
    assert min(keys) < 0 < max(keys)  # both signs are used
    assert postgres_lock_key("outbox-relay") == postgres_lock_key("outbox-relay")
