"""Console commands of accounts: ``app create-superuser`` and ``app reset-password``."""

import argparse
import getpass
import logging
import sys
from collections.abc import Callable
from typing import TextIO

from sqlalchemy.orm import Session

from app.modules.accounts.application.superuser import (
    CreateSuperuserCommand,
    NotLocalUserError,
    ResetPasswordCommand,
    SuperuserAlreadyExistsError,
    UserNotFoundError,
    UsernameAlreadyExistsError,
    has_superuser,
)
# Plain logging.getLogger (what get_logger returns): importing app.shared logging loads
# config.settings, and `app generate-key` must work before the .env exists.
logger = logging.getLogger(__name__)

# Same limits as the HTTP schemas (auth_schemas, user_schemas).
PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128
USERNAME_MIN_LENGTH = 3
USERNAME_MAX_LENGTH = 100


class CommandError(Exception):
    """A problem the user can fix; the message is printed and the exit code is 1."""


class ConsoleIO:
    """Terminal access, replaceable in tests."""

    def __init__(
        self,
        *,
        stdin: TextIO | None = None,
        stdout: TextIO | None = None,
        stderr: TextIO | None = None,
        prompt: Callable[[str], str] | None = None,
        secret_prompt: Callable[[str], str] | None = None,
    ) -> None:
        self.stdin = stdin or sys.stdin
        self.stdout = stdout or sys.stdout
        self.stderr = stderr or sys.stderr
        self.prompt = prompt or input
        self.secret_prompt = secret_prompt or getpass.getpass


def open_console_commands(session_factory: Callable[[], Session] | None = None):
    # Imported here because wiring loads config.settings, which needs DATABASE_URL and
    # SECRET_KEY; that way `app generate-key` works before the .env exists.
    from app.modules.accounts.wiring import open_accounts_services as _open

    return _open(session_factory)


def register_commands(subparsers: argparse._SubParsersAction) -> None:
    create = subparsers.add_parser(
        "create-superuser",
        help="Create the first super_admin of the instance.",
        description=(
            "Create the first super_admin. Asks for the username and the password "
            "(twice, without echo). Fails if a super_admin already exists."
        ),
    )
    create.add_argument("--username", help="Username; asked for if missing.")
    create.add_argument(
        "--password-stdin",
        action="store_true",
        help="Read the password from the first line of standard input (for scripts).",
    )
    create.set_defaults(handler=create_superuser_command)

    reset = subparsers.add_parser(
        "reset-password",
        help="Set a new password for a local user.",
        description=(
            "Set a new password for a local user. Asks for it twice, without echo. "
            "Closes every session of the user; an access token already issued lasts until it expires."
        ),
    )
    reset.add_argument("username", help="User whose password is reset.")
    reset.add_argument(
        "--password-stdin",
        action="store_true",
        help="Read the new password from the first line of standard input (for scripts).",
    )
    reset.set_defaults(handler=reset_password_command)


def create_superuser_command(
    args: argparse.Namespace,
    io: ConsoleIO,
    session_factory: Callable[[], Session] | None = None,
) -> int:
    username = _read_username(args.username, io)
    password = _read_password(args.password_stdin, io)

    with open_console_commands(session_factory) as commands:
        try:
            user = commands.create_superuser.execute(
                CreateSuperuserCommand(username=username, password=password)
            )
        except SuperuserAlreadyExistsError as error:
            raise CommandError(
                "A super_admin already exists. Use 'app reset-password <username>' to recover access."
            ) from error
        except UsernameAlreadyExistsError as error:
            raise CommandError(f"Username '{username}' is already taken.") from error

    logger.info("Super admin created from console user_id=%s username=%s", user.id, user.username)
    print(f"Super admin '{user.username}' created.", file=io.stdout)
    return 0


def reset_password_command(
    args: argparse.Namespace,
    io: ConsoleIO,
    session_factory: Callable[[], Session] | None = None,
) -> int:
    username = args.username.strip()
    password = _read_password(args.password_stdin, io)

    with open_console_commands(session_factory) as commands:
        try:
            user = commands.reset_password.execute(
                ResetPasswordCommand(username=username, new_password=password)
            )
        except UserNotFoundError as error:
            raise CommandError(f"User '{username}' does not exist.") from error
        except NotLocalUserError as error:
            raise CommandError(
                f"User '{username}' signs in with OIDC; its password is managed by the provider."
            ) from error

    logger.warning("Password reset from console user_id=%s username=%s", user.id, user.username)
    print(
        f"Password of '{user.username}' changed and every session closed. "
        "An access token already issued lasts until it expires.",
        file=io.stdout,
    )
    return 0


def warn_if_no_superuser(session_factory: Callable[[], Session] | None = None) -> None:
    """Log a warning at startup when the instance has no super_admin.

    Why it exists:
        Decision 31: without a super_admin the API still starts (failing would
        make Docker restart it in a loop), but it tells the owner on every
        start how to create one. A database error is logged and ignored, so
        this check never stops the API from starting.
    """
    try:
        with open_console_commands(session_factory) as commands:
            exists = has_superuser(commands.user_repository)
    except Exception:
        logger.exception("Could not check whether a super admin exists")
        return

    if not exists:
        logger.warning(
            "No super admin exists. Create one with: "
            "docker compose exec api app create-superuser"
        )


def _read_username(value: str | None, io: ConsoleIO) -> str:
    username = (value if value is not None else io.prompt("Username: ")).strip()
    if not USERNAME_MIN_LENGTH <= len(username) <= USERNAME_MAX_LENGTH:
        raise CommandError(
            f"The username must have between {USERNAME_MIN_LENGTH} and {USERNAME_MAX_LENGTH} characters."
        )
    return username


def _read_password(from_stdin: bool, io: ConsoleIO) -> str:
    if from_stdin:
        password = io.stdin.readline().rstrip("\r\n")
    else:
        password = io.secret_prompt("Password: ")
        if io.secret_prompt("Password (again): ") != password:
            raise CommandError("The passwords do not match.")

    if not PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH:
        raise CommandError(
            f"The password must have between {PASSWORD_MIN_LENGTH} and {PASSWORD_MAX_LENGTH} characters."
        )
    return password
