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
