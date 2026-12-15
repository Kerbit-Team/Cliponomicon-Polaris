"""Helpers of the tests that run against a real engine: MySQL, MariaDB or PostgreSQL (``./run engines``, B-096)."""

from pathlib import Path

from sqlalchemy import Engine, text

from app.shared.infrastructure.db.base import Base

ROOT = Path(__file__).resolve().parents[1]


def alembic_config():
    from alembic.config import Config

    config = Config()  # without alembic.ini, whose logging section would silence the loggers the tests read
    config.set_main_option("script_location", str(ROOT / "migrations"))
    return config


def migrate(url: str, revision: str) -> None:
    """``alembic upgrade`` to ``revision``, or ``downgrade`` when it is ``base`` or ``-1``."""
    from alembic import command

    from config.settings import settings

    assert settings.database_url == url, "DATABASE_URL must be the database of the tests: the migrations use it"
    (command.downgrade if revision in ("base", "-1") else command.upgrade)(alembic_config(), revision)


def empty_tables(engine: Engine) -> None:
    """Every table without rows and its counters at the start, so each test finds a new database."""
    names = [table.name for table in Base.metadata.sorted_tables]
    quoted = engine.dialect.identifier_preparer.quote
    with engine.begin() as connection:
        if engine.dialect.name == "postgresql":
            connection.execute(text("SET lock_timeout = '10s'"))  # a session a test left open: say it, do not hang
            connection.execute(text(f"TRUNCATE {', '.join(map(quoted, names))} RESTART IDENTITY CASCADE"))
            return
        connection.execute(text("SET FOREIGN_KEY_CHECKS=0"))
        for name in names:
            connection.execute(text(f"DELETE FROM {quoted(name)}"))
        connection.execute(text("SET FOREIGN_KEY_CHECKS=1"))
