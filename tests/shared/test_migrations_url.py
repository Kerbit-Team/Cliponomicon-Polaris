import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIRST = "901bbc9946c5"


@pytest.mark.unit
def test_the_migrations_take_a_password_with_encoded_characters() -> None:
    # In a process of its own: the migrations read DATABASE_URL when the settings load. --sql only prints, so no server.
    env = {**os.environ, "DATABASE_URL": "mysql+pymysql://app:p%40ss%2Fw%25rd@db.example.com/polaris", "SECRET_KEY": "test"}
    done = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", FIRST, "--sql"], cwd=ROOT, env=env, capture_output=True, text=True
    )

    assert done.returncode == 0, done.stderr[-500:]
    assert "CREATE TABLE users" in done.stdout
