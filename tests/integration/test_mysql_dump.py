"""The MySQL adapter of ``DatabaseBackupTool`` against a real server (B-080)."""

import gzip
import os
import shutil

import pytest

from app.modules.backups.domain.ports import DatabaseBackupError
from app.modules.backups.infrastructure.mysql_dump import MysqlDumpTool


@pytest.mark.integration
def test_mysqldump_writes_a_compressed_dump_that_creates_the_tables(tmp_path) -> None:
    url = os.getenv("MYSQL_INTEGRATION_URL")
    if not url or shutil.which("mysqldump") is None:
        pytest.skip("Set MYSQL_INTEGRATION_URL and install mysqldump to run this test")
    target = tmp_path / "dump.sql.gz"

    MysqlDumpTool(url).dump(target)

    text = gzip.decompress(target.read_bytes()).decode()
    assert "-- Dump completed" in text
    assert list(tmp_path.iterdir()) == [target]  # the options file with the password is gone


@pytest.mark.integration
def test_a_wrong_password_is_an_error_without_the_password(tmp_path) -> None:
    url = os.getenv("MYSQL_INTEGRATION_URL")
    if not url or shutil.which("mysqldump") is None:
        pytest.skip("Set MYSQL_INTEGRATION_URL and install mysqldump to run this test")
    from sqlalchemy.engine import make_url

    wrong = make_url(url).set(password="not-the-password")

    with pytest.raises(DatabaseBackupError) as error:
        MysqlDumpTool(wrong.render_as_string(hide_password=False)).dump(tmp_path / "dump.sql.gz")

    assert "not-the-password" not in str(error.value)
    assert "Access denied" in str(error.value)


@pytest.mark.integration
def test_loading_a_dump_replaces_every_table_of_the_database(tmp_path) -> None:
    url = os.getenv("MYSQL_INTEGRATION_URL")
    if not url or shutil.which("mysqldump") is None or shutil.which("mysql") is None:
        pytest.skip("Set MYSQL_INTEGRATION_URL and install mysqldump and mysql to run this test")
    from uuid import uuid4

    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url
    from sqlalchemy.exc import SQLAlchemyError

    # A database of its own: loading drops every table of the target.
    scratch = f"restore_{uuid4().hex[:10]}"
    server = create_engine(url)
    try:
        with server.begin() as connection:
            connection.execute(text(f"CREATE DATABASE `{scratch}`"))
    except SQLAlchemyError:
        server.dispose()
        pytest.skip("The integration user cannot create a scratch database")
    target_url = make_url(url).set(database=scratch).render_as_string(hide_password=False)
    engine = create_engine(target_url)
    try:
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE kept (n INT PRIMARY KEY)"))
            connection.execute(text("INSERT INTO kept VALUES (1)"))
        tool, dump = MysqlDumpTool(target_url), tmp_path / "dump.sql.gz"
        tool.dump(dump)
        with engine.begin() as connection:
            connection.execute(text("INSERT INTO kept VALUES (2)"))
            connection.execute(text("CREATE TABLE later (n INT)"))  # as a newer migration would

        tool.load(dump)

        with engine.connect() as connection:
            assert connection.execute(text("SELECT n FROM kept")).scalars().all() == [1]
            assert connection.execute(text("SHOW TABLES")).scalars().all() == ["kept"]
        assert list(tmp_path.iterdir()) == [dump]  # the options file with the password is gone
    finally:
        engine.dispose()
        with server.begin() as connection:
            connection.execute(text(f"DROP DATABASE IF EXISTS `{scratch}`"))
        server.dispose()
