from collections.abc import Generator

from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from config.settings import settings

def new_engine(database_url: str) -> Engine:
    """The engine of the app, with the same behaviour on MySQL, MariaDB and PostgreSQL.

    Why it exists:
        Since 11.6, MariaDB refuses to lock a row that another transaction
        changed after this one began reading («Record has changed since last
        read»), so two people marking the same clip at once would get a 500.
        The code expects what MySQL does: the lock reads the newest row
        (B-096).
    """
    options = {}
    if make_url(database_url).get_backend_name() == "mariadb":
        options["connect_args"] = {"init_command": "SET SESSION innodb_snapshot_isolation = OFF"}
    return create_engine(database_url, pool_pre_ping=True, **options)


engine = new_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
