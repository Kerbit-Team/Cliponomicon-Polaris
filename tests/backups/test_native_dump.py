"""Whose dump a file is, and how the programs of PostgreSQL get the connection (B-096)."""

import gzip
import os

import pytest

from app.modules.backups.domain.ports import DatabaseBackupError
from app.modules.backups.infrastructure.mysql_dump import MariadbDumpTool, MysqlDumpTool
from app.modules.backups.infrastructure.postgres_dump import PostgresDumpTool, pgpass_line
from app.modules.backups.wiring import _dump_tool
from app.shared.wiring import UnsupportedDatabaseError

HEADS = {
    "MySQL": "-- MySQL dump 10.13  Distrib 8.4.13, for Linux (x86_64)\n",
    "MariaDB": "/*M!999999\\- enable the sandbox mode */ \n-- MariaDB dump 10.20-11.8.9-MariaDB\n",
    "PostgreSQL": "--\n-- PostgreSQL database dump\n--\n",
}
URLS = {
    "MySQL": "mysql+pymysql://app:secret@db/polaris",
    "MariaDB": "mariadb+pymysql://app:secret@db/polaris",
    "PostgreSQL": "postgresql+psycopg://app:secret@db/polaris",
}


@pytest.mark.unit
@pytest.mark.parametrize("engine", list(URLS))
def test_each_engine_takes_only_its_own_dumps(tmp_path, engine) -> None:
    tool = _dump_tool(URLS[engine])
    assert type(tool) is {"MySQL": MysqlDumpTool, "MariaDB": MariadbDumpTool, "PostgreSQL": PostgresDumpTool}[engine]
    for name, head in HEADS.items():
        dump = tmp_path / f"{name}.sql.gz"
        dump.write_bytes(gzip.compress(head.encode()))
        if name == engine:
            tool.check(dump)
        else:
            with pytest.raises(DatabaseBackupError, match=f"es de {name} y esta instancia usa {engine}"):
                tool.check(dump)


@pytest.mark.unit
def test_a_file_that_is_no_dump_and_an_engine_without_program_are_errors(tmp_path) -> None:
    dump = tmp_path / "dump.sql.gz"
    dump.write_bytes(gzip.compress(b"hello"))
    with pytest.raises(DatabaseBackupError, match="No se reconoce"):
        _dump_tool(URLS["MySQL"]).check(dump)
    with pytest.raises(UnsupportedDatabaseError, match="sqlite"):
        _dump_tool("sqlite+pysqlite:///:memory:")


@pytest.mark.unit
def test_the_password_of_postgresql_goes_in_a_private_file_that_does_not_stay(monkeypatch) -> None:
    monkeypatch.setenv("PGPASSWORD", "of-another-program")
    tool = PostgresDumpTool("postgresql+psycopg://app:se:cr#et@db:5433/polaris?sslmode=require")

    with tool._connection() as env:
        path = env["PGPASSFILE"]
        assert os.stat(path).st_mode & 0o777 == 0o600
        assert open(path).read() == "db:5433:polaris:app:se\\:cr#et\n"
        assert (env["PGHOST"], env["PGPORT"], env["PGSSLMODE"]) == ("db", "5433", "require")
        assert "PGPASSWORD" not in env

    assert not os.path.exists(path)
    assert pgpass_line("a\\b") == "a\\\\b\n"
