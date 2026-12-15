"""The MySQL adapter without a server (B-080): the options file and a broken destination."""

import errno
import sys

import pytest

from app.modules.backups.infrastructure import mysql_dump, native_dump
from app.modules.backups.infrastructure.mysql_dump import MysqlDumpTool, options_file_text


@pytest.mark.unit
def test_values_are_quoted_so_a_hash_or_a_backslash_is_not_cut() -> None:
    text = options_file_text("app", 'p#a\\s"s', "mysql", None)

    assert text.splitlines() == [
        "[client]", 'user="app"', 'password="p#a\\\\s\\"s"', 'host="mysql"', "port=3306",
    ]


@pytest.mark.unit
def test_a_failed_write_does_not_leave_the_dump_process_behind(tmp_path, monkeypatch) -> None:
    started = []
    real_popen = native_dump.subprocess.Popen

    def popen(command, **kwargs):
        # A dump that never ends, in place of mysqldump.
        process = real_popen([sys.executable, "-c", "import sys\nwhile True: sys.stdout.write('x' * 65536)"], **kwargs)
        started.append(process)
        return process

    class FullDisk:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def write(self, chunk):
            raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(native_dump.shutil, "which", lambda program: "/usr/bin/mysqldump")
    monkeypatch.setattr(native_dump.subprocess, "Popen", popen)
    monkeypatch.setattr(native_dump.gzip, "open", lambda target, mode: FullDisk())
    monkeypatch.setattr(mysql_dump.tempfile, "tempdir", str(tmp_path))

    with pytest.raises(OSError, match="No space"):
        MysqlDumpTool("mysql+pymysql://app:secret@mysql/polaris").dump(tmp_path / "dump.sql.gz")

    assert len(started) == 1 and started[0].poll() is not None  # killed and reaped
    assert list(tmp_path.iterdir()) == []  # the options file is gone too
