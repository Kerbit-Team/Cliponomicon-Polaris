import io
import logging

import pytest
from sqlalchemy import select

from app.bootstrap.cli import generate_key, main
from app.modules.accounts.application.password_hasher import PasswordHasher
from app.modules.accounts.entrypoints.cli import ConsoleIO, warn_if_no_superuser
from app.modules.accounts.infrastructure.models import UserModel


def console(*, stdin: str = "", prompts: list[str] | None = None, secrets: list[str] | None = None):
    prompts = list(prompts or [])
    secrets = list(secrets or [])
    return ConsoleIO(
        stdin=io.StringIO(stdin),
        stdout=io.StringIO(),
        stderr=io.StringIO(),
        prompt=lambda _text: prompts.pop(0),
        secret_prompt=lambda _text: secrets.pop(0),
    )


def users(read):
    return {user.username: user for user in read(select(UserModel))}


@pytest.mark.unit
def test_generate_key_is_32_random_bytes_in_urlsafe_base64() -> None:
    import base64

    first, second = generate_key(), generate_key()

    assert len(base64.urlsafe_b64decode(first)) == 32
    assert first != second


@pytest.mark.unit
def test_generate_key_prints_only_the_key() -> None:
    terminal = console()

    assert main(["generate-key"], terminal) == 0
    assert len(terminal.stdout.getvalue().strip()) == 44


@pytest.mark.db
def test_create_superuser_interactive_saves_super_admin(session_factory, read) -> None:
    terminal = console(prompts=["  root  "], secrets=["long-secret", "long-secret"])

    assert main(["create-superuser"], terminal, session_factory) == 0

    root = users(read)["root"]
    assert root.role == "super_admin"
    assert PasswordHasher().verify_password("long-secret", root.password_hash)
    assert "created" in terminal.stdout.getvalue()


@pytest.mark.db
def test_create_superuser_reads_password_from_stdin(session_factory, read) -> None:
    terminal = console(stdin="long-secret\n")

    assert main(["create-superuser", "--username", "root", "--password-stdin"], terminal, session_factory) == 0
    assert PasswordHasher().verify_password("long-secret", users(read)["root"].password_hash)


@pytest.mark.db
def test_create_superuser_rejects_mismatched_passwords(session_factory, read) -> None:
    terminal = console(prompts=["root"], secrets=["long-secret", "other-secret"])

    assert main(["create-superuser"], terminal, session_factory) == 1
    assert "do not match" in terminal.stderr.getvalue()
    assert users(read) == {}


@pytest.mark.db
def test_create_superuser_rejects_short_password(session_factory, read) -> None:
    terminal = console(stdin="short\n")

    assert main(["create-superuser", "--username", "root", "--password-stdin"], terminal, session_factory) == 1
    assert "between 8 and 128" in terminal.stderr.getvalue()
    assert users(read) == {}


@pytest.mark.db
def test_create_superuser_fails_when_one_exists(session_factory, read) -> None:
    main(["create-superuser", "--username", "root", "--password-stdin"], console(stdin="long-secret\n"), session_factory)
    terminal = console(stdin="long-secret\n")

    assert main(["create-superuser", "--username", "second", "--password-stdin"], terminal, session_factory) == 1
    assert "already exists" in terminal.stderr.getvalue()
    assert set(users(read)) == {"root"}


@pytest.mark.db
def test_create_superuser_fails_when_username_is_taken(session_factory, owner, read) -> None:
    terminal = console(stdin="long-secret\n")

    assert main(["create-superuser", "--username", "owner", "--password-stdin"], terminal, session_factory) == 1
    assert "already taken" in terminal.stderr.getvalue()
    assert users(read)["owner"].role == "user"


@pytest.mark.db
def test_reset_password_changes_password(session_factory, owner, read) -> None:
    terminal = console(secrets=["new-long-secret", "new-long-secret"])

    assert main(["reset-password", "owner"], terminal, session_factory) == 0
    assert PasswordHasher().verify_password("new-long-secret", users(read)["owner"].password_hash)


@pytest.mark.db
def test_reset_password_closes_every_session_of_the_user(session_factory, owner, read) -> None:
    from app.modules.accounts.application.sessions import SessionTokens
    from app.modules.accounts.domain.sessions import SessionPolicy
    from app.modules.accounts.infrastructure.mappers import user_model_to_domain
    from app.modules.accounts.infrastructure.sessions import AuthSessionModel, SqlAlchemySessionRepository
    from tests.fakes import FakeClock

    with session_factory() as db:
        SessionTokens(SqlAlchemySessionRepository(db), SessionPolicy, FakeClock()).open(
            user_model_to_domain(owner), remember=True, user_agent=None
        )
        db.commit()

    assert main(["reset-password", "owner"], console(secrets=["new-long-secret"] * 2), session_factory) == 0
    with session_factory() as db:
        assert [row.revoked_reason for row in db.query(AuthSessionModel)] == ["password_reset"]


@pytest.mark.db
def test_reset_password_fails_for_unknown_user(session_factory) -> None:
    terminal = console(stdin="new-long-secret\n")

    assert main(["reset-password", "ghost", "--password-stdin"], terminal, session_factory) == 1
    assert "does not exist" in terminal.stderr.getvalue()


@pytest.mark.db
def test_reset_password_fails_for_oidc_user(session_factory, owner, read) -> None:
    with session_factory() as setup:
        setup.get(UserModel, owner.id).auth_provider = "oidc"
        setup.commit()
    terminal = console(stdin="new-long-secret\n")

    assert main(["reset-password", "owner", "--password-stdin"], terminal, session_factory) == 1
    assert "OIDC" in terminal.stderr.getvalue()
    assert users(read)["owner"].password_hash == "hashed"


@pytest.mark.db
def test_startup_warns_when_there_is_no_superuser(session_factory, caplog) -> None:
    with caplog.at_level(logging.WARNING):
        warn_if_no_superuser(session_factory)

    assert "No super admin exists" in caplog.text


@pytest.mark.db
def test_startup_is_quiet_when_a_superuser_exists(session_factory, caplog) -> None:
    main(["create-superuser", "--username", "root", "--password-stdin"], console(stdin="long-secret\n"), session_factory)

    with caplog.at_level(logging.WARNING):
        warn_if_no_superuser(session_factory)

    assert "No super admin exists" not in caplog.text


@pytest.mark.unit
def test_startup_check_never_raises_when_the_database_fails(caplog) -> None:
    def broken_session():
        raise RuntimeError("database down")

    warn_if_no_superuser(broken_session)

    assert "Could not check" in caplog.text


@pytest.mark.unit
def test_generate_key_works_without_settings(tmp_path) -> None:
    import os
    import pathlib
    import subprocess
    import sys

    project_root = pathlib.Path(__file__).resolve().parents[2]
    env = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(project_root)}

    # From another folder, so the project's .env cannot be read.
    result = subprocess.run(
        [sys.executable, "-m", "app", "generate-key"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert len(result.stdout.strip()) == 44
