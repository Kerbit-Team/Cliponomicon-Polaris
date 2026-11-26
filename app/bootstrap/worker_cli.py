"""``app worker <piece>``: run a piece of the worker role in the foreground (step 1.5c).

Everything heavy is imported inside the handler: ``app generate-key`` builds the
same parser and must not load ``config.settings``.
"""

import argparse
import signal
import threading


def run_relay_command(_args: argparse.Namespace, _io, session_factory=None) -> int:
    """``app worker relay``: run the outbox relay until SIGTERM or Ctrl+C.

    Why it exists:
        Until the supervisor of step 1.7 runs the worker role pieces, the relay
        is its own process (``relay`` service in the dev compose). Several can
        run: the lock picks the active one and the rest wait as standby.
    """
    from app.bootstrap.messaging import relay_config
    from app.bootstrap.settings_sections import register_settings_sections
    from app.shared.infrastructure.db.session import SessionLocal
    from app.shared.infrastructure.logging import set_worker_name
    from app.shared.infrastructure.messaging.relay import OutboxRelay
    from app.shared.wiring import get_distributed_lock, get_event_bus

    register_settings_sections()
    set_worker_name("outbox_relay")
    stop = threading.Event()
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, lambda *_: stop.set())
    bus = get_event_bus()
    relay = OutboxRelay(session_factory or SessionLocal, bus, get_distributed_lock(), relay_config)
    try:
        relay.run(stop)
    finally:
        bus.close()
    return 0


def register_commands(subparsers: argparse._SubParsersAction) -> None:
    worker = subparsers.add_parser(
        "worker",
        help="Run a piece of the worker role.",
        description="Run a piece of the worker role in the foreground.",
    )
    pieces = worker.add_subparsers(dest="piece", metavar="<piece>", required=True)
    relay = pieces.add_parser(
        "relay",
        help="Publish the outbox to NATS (one active instance; the rest wait).",
        description="Publish the outbox to NATS in order. Stops with SIGTERM or Ctrl+C.",
    )
    relay.set_defaults(handler=run_relay_command)
