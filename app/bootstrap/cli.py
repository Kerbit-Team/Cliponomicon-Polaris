"""The ``app`` console command: it gathers the commands of every module."""

import argparse
import base64
import secrets
import sys
from collections.abc import Callable, Sequence

from sqlalchemy.orm import Session

from app.modules.accounts.entrypoints.cli import CommandError, ConsoleIO
from app.bootstrap.media_cli import register_commands as register_media_commands
from app.bootstrap.notifications_cli import register_commands as register_notifications_commands
from app.bootstrap.restore_cli import register_commands as register_restore_commands
from app.bootstrap.worker_cli import register_commands as register_worker_commands
from app.modules.accounts.entrypoints.cli import register_commands as register_accounts_commands

KEY_BYTES = 32


def generate_key() -> str:
    """Return a random 32-byte key, encoded in URL-safe base64 with padding.

    Why it exists:
        Decision 32b: ``SECRET_KEY`` and ``ENCRYPTION_KEY`` must be long random
        values, not words typed by hand. This format is also the one Fernet
        expects, so the key will work for the encrypted settings of step 1.3.
    """
    return base64.urlsafe_b64encode(secrets.token_bytes(KEY_BYTES)).decode("ascii")


def _generate_key_command(_args: argparse.Namespace, io: ConsoleIO, _session_factory=None) -> int:
    print(generate_key(), file=io.stdout)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="app",
        description="Administration commands of the instance.",
    )
    subparsers = parser.add_subparsers(dest="command", metavar="<command>", required=True)

    key = subparsers.add_parser(
        "generate-key",
        help="Print a random key for SECRET_KEY or ENCRYPTION_KEY.",
        description="Print a random 32-byte key in URL-safe base64. Nothing is saved.",
    )
    key.set_defaults(handler=_generate_key_command)

    register_accounts_commands(subparsers)
    register_worker_commands(subparsers)
    register_media_commands(subparsers)
    register_notifications_commands(subparsers)
    register_restore_commands(subparsers)
    return parser


def main(
    argv: Sequence[str] | None = None,
    io: ConsoleIO | None = None,
    session_factory: Callable[[], Session] | None = None,
) -> int:
    io = io or ConsoleIO()
    args = build_parser().parse_args(argv)
    if args.command != "generate-key":
        # generate-key prints only the key, so it can be used as KEY=$(app generate-key),
        # and it must not load config.settings, which needs the .env.
        from app.shared.infrastructure.logging import configure_logging

        configure_logging()

    try:
        return args.handler(args, io, session_factory)
    except CommandError as error:
        print(f"Error: {error}", file=io.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.", file=io.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
