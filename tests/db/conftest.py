import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import configure_mappers, sessionmaker

import app.bootstrap.models  # noqa: F401  (registers every model)
from app.modules.accounts.infrastructure.models import UserModel
from app.shared.infrastructure.db.base import Base


@pytest.fixture
def engine(tmp_path):
    # A file, not :memory:, so each session gets its own connection and only
    # sees what other sessions committed.
    engine = create_engine(f"sqlite+pysqlite:///{tmp_path / 'test.db'}")

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _record):
        # SQLite ignores foreign keys unless asked; MySQL always enforces them.
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    @event.listens_for(engine, "savepoint")
    def _begin_before_savepoint(conn, _name):
        # Without a transaction open, releasing a savepoint commits in SQLite; MySQL always has one.
        if not conn.connection.dbapi_connection.in_transaction:
            conn.exec_driver_sql("BEGIN")

    configure_mappers()
    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def session_factory(engine):
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)


@pytest.fixture
def session(session_factory):
    with session_factory() as session:
        yield session


@pytest.fixture
def read(session_factory):
    """Run a query in a fresh session: it only sees what was committed."""

    def _read(statement):
        with session_factory() as other:
            return other.scalars(statement).all()

    return _read


@pytest.fixture
def owner(session_factory):
    with session_factory() as setup:
        user = UserModel(
            username="owner",
            display_name="Owner",
            password_hash="hashed",
            ldap=False,
            role="user",
            is_active=True,
        )
        setup.add(user)
        setup.commit()
        return setup.scalar(select(UserModel).where(UserModel.username == "owner"))
