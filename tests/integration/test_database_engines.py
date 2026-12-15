"""What each engine has of its own, against a real server: lock, dumps, migrations and comparisons (B-096).

``./run engines`` runs them on MySQL, MariaDB and PostgreSQL; without ``ENGINE_TESTS_URL`` they are skipped.
"""

import gzip
import os
import time
from threading import Thread
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

import app.bootstrap.models  # noqa: F401  (registers every model)
from app.modules.accounts.entrypoints.user_routes import MAX_AVATAR_BYTES
from app.modules.accounts.infrastructure.models import UserModel
from app.modules.accounts.infrastructure.repository import SqlAlchemyUserRepository
from app.modules.backups.domain.ports import DatabaseBackupError
from app.modules.backups.wiring import _dump_tool
from app.modules.catalog.infrastructure.models import VideoCategoryModel, VideoTagModel
from app.modules.catalog.infrastructure.repository import SqlAlchemyVideoCategoryRepository, SqlAlchemyVideoTagRepository
from app.shared.infrastructure.db.base import Base
from app.shared.infrastructure.idempotency import IdempotencyRepository
from app.shared.wiring import get_distributed_lock
from tests.engines import empty_tables, migrate
from tests.shared.lock_contract import check_distributed_lock_contract

URL = os.getenv("ENGINE_TESTS_URL")

pytestmark = [pytest.mark.integration, pytest.mark.skipif(not URL, reason="Run it with ./run engines")]


@pytest.fixture
def engine():
    migrate(URL, "head")
    engine = create_engine(URL, poolclass=NullPool)
    empty_tables(engine)
    yield engine
    migrate(URL, "head")  # a test may have left the database without tables
    empty_tables(engine)
    engine.dispose()


@pytest.fixture
def session(engine):
    with sessionmaker(bind=engine, autoflush=False)() as session:
        yield session


def _user(name: str) -> UserModel:
    return UserModel(username=name, password_hash="x", role="user")


# --- the lock ------------------------------------------------------------------------


def _kill(handle) -> None:
    """Another connection ends the holder's one, as if its process had died."""
    postgres = URL.startswith("postgresql")
    which, kill = (
        ("SELECT pg_backend_pid()", "SELECT pg_terminate_backend({})")
        if postgres
        else ("SELECT CONNECTION_ID()", "KILL CONNECTION {}")
    )
    holder = int(handle._connection.execute(text(which)).scalar())
    admin = create_engine(URL, poolclass=NullPool)
    with admin.connect() as connection:
        connection.execute(text(kill.format(holder)))
    time.sleep(0.2)


def test_the_lock_meets_the_contract() -> None:
    check_distributed_lock_contract(lambda: get_distributed_lock(URL), _kill)


def test_the_lock_waits_for_its_turn_and_gives_up_on_time() -> None:
    name = f"wait-{uuid4()}"
    held = get_distributed_lock(URL).acquire(name)

    started = time.monotonic()
    assert get_distributed_lock(URL).acquire(name, wait_seconds=1) is None
    assert 0.8 <= time.monotonic() - started < 5

    Thread(target=lambda: (time.sleep(0.5), held.release())).start()
    taken = get_distributed_lock(URL).acquire(name, wait_seconds=10)
    assert taken is not None and taken.is_held()
    taken.release()


# --- the dumps -----------------------------------------------------------------------


def test_a_dump_comes_back_whole_and_without_what_came_later(engine, tmp_path) -> None:
    tool, dump = _dump_tool(URL), tmp_path / "dump.sql.gz"
    name, bio, avatar = "Peña", "emoji 🎮, «comillas», 'a' \\ y\nsalto", bytes(range(256)) * 10
    with sessionmaker(bind=engine)() as session:
        user = _user(name)
        user.bio, user.avatar_image = bio, avatar
        session.add(user)
        session.commit()

    tool.dump(dump)
    tool.check(dump)
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE later (n INT PRIMARY KEY)"))  # as a newer migration would
        connection.execute(text("DELETE FROM users"))
    tool.load(dump)

    with sessionmaker(bind=engine)() as session:
        stored = session.query(UserModel).one()
        assert (stored.username, stored.bio, stored.avatar_image) == (name, bio, avatar)
    assert set(inspect(engine).get_table_names()) == {*Base.metadata.tables, "alembic_version"}
    migrate(URL, "head")  # a loaded copy can be migrated
    with sessionmaker(bind=engine)() as session:
        session.add(_user("PENA"))  # the names still compare the same way
        with pytest.raises(IntegrityError):
            session.commit()
    assert list(tmp_path.iterdir()) == [dump]


def test_a_wrong_password_is_an_error_without_the_password(tmp_path) -> None:
    wrong = make_url(URL).set(password="not-the-password").render_as_string(hide_password=False)

    with pytest.raises(DatabaseBackupError) as error:
        _dump_tool(wrong).dump(tmp_path / "dump.sql.gz")

    assert "not-the-password" not in str(error.value)
    assert "denied" in str(error.value) or "authentication failed" in str(error.value)


def test_a_broken_dump_is_an_error(engine, tmp_path) -> None:
    dump = tmp_path / "dump.sql.gz"
    dump.write_bytes(gzip.compress(b"this is not SQL;\n"))
    tool = _dump_tool(URL)
    with pytest.raises(DatabaseBackupError, match="No se reconoce"):
        tool.check(dump)
    with pytest.raises(DatabaseBackupError, match="terminó con el código"):
        tool.load(dump)
    if engine.dialect.name == "postgresql":  # it can undo the whole load
        assert inspect(engine).has_table("users")


# --- the migrations ------------------------------------------------------------------


def test_the_migrations_go_down_and_up_again() -> None:
    migrate(URL, "head")
    # MySQL and MariaDB cannot go further down: findings/2026-12-15-downgrade-mysql.md
    migrate(URL, "base" if URL.startswith("postgresql") else "-1")
    engine = create_engine(URL, poolclass=NullPool)
    if engine.dialect.name == "postgresql":
        assert set(inspect(engine).get_table_names()) <= {"alembic_version"}
    migrate(URL, "head")
    assert set(inspect(engine).get_table_names()) == {*Base.metadata.tables, "alembic_version"}


SAME_AS_THE_PRIMARY_KEY = ("uq_video_category_assignments_video_category", "uq_video_tag_assignments_video_tag")


def test_the_migrated_tables_are_those_of_the_models(engine) -> None:
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    with engine.connect() as connection:
        changes = compare_metadata(MigrationContext.configure(connection, opts={"compare_type": True}), Base.metadata)
    # PostgreSQL does not repeat a unique constraint that is the same as the primary key of its table.
    assert [change for change in changes if change[1].name not in SAME_AS_THE_PRIMARY_KEY] == []


# --- the sizes ---------------------------------------------------------------------


def test_the_biggest_avatar_the_api_takes_fits(session) -> None:
    user, image = _user("ana"), b"\x89PNG\r\n\x1a\n".ljust(MAX_AVATAR_BYTES, b"\xff")
    user.avatar_image = image
    session.add(user)
    session.commit()
    session.expire_all()

    assert user.avatar_image == image


# --- the transactions ----------------------------------------------------------------


def test_a_key_neither_saves_nor_undoes_what_the_request_wrote(engine, session) -> None:
    """The key of a repeated upload has a session of its own (B-107); SQLite cannot run it: it takes one writer."""
    keys = IdempotencyRepository(sessionmaker(bind=engine))
    reserve = {"scope": "videos.upload", "user_id": "u1", "key": "k1", "request_hash": "h1"}
    session.add(VideoTagModel(name="pending"))
    session.flush()

    assert keys.start(**reserve)[1]
    record, created = keys.start(**reserve)  # refused by the unique index
    keys.complete(record, response_status_code=201, response_body={})

    assert not created
    with engine.connect() as other:
        assert other.scalars(select(VideoTagModel.name)).all() == []
    session.commit()
    assert session.scalars(select(VideoTagModel.name)).all() == ["pending"]


# --- the comparisons -----------------------------------------------------------------


@pytest.mark.parametrize("other", ["ana pena", "ANA PEÑA", "Aná Peña"])
def test_a_name_is_the_same_with_other_case_or_accents(session, other) -> None:
    session.add_all([_user("Ana Peña"), VideoCategoryModel(name="Ana Peña"), VideoTagModel(name="Ana Peña")])
    session.commit()

    assert SqlAlchemyUserRepository(session).get_by_username(other).username == "Ana Peña"
    for repeated in (_user(other), VideoCategoryModel(name=other), VideoTagModel(name=other)):
        session.add(repeated)
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()


def test_a_search_finds_a_text_without_its_accents(session) -> None:
    session.add_all([VideoCategoryModel(name="Canción de Otoño"), VideoTagModel(name="cancion"), VideoTagModel(name="otra")])
    session.commit()

    categories, tags = SqlAlchemyVideoCategoryRepository(session), SqlAlchemyVideoTagRepository(session)
    assert [category.name for category in categories.search(name="CANCION")] == ["Canción de Otoño"]
    assert [category.name for category in categories.search(name="otoño")] == ["Canción de Otoño"]
    assert [tag.name for tag in tags.search(name="Canción")] == ["cancion"]
