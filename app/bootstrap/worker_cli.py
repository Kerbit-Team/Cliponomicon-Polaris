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
    from app.shared.wiring import get_distributed_lock, get_event_bus, maintenance_on

    register_settings_sections()
    set_worker_name("outbox_relay")
    stop = threading.Event()
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, lambda *_: stop.set())
    bus = get_event_bus()
    relay = OutboxRelay(
        session_factory or SessionLocal, bus, get_distributed_lock(), relay_config, paused=maintenance_on
    )
    try:
        relay.run(stop)
    finally:
        bus.close()
    return 0


def _wake_relay_on_commit() -> None:
    from app.bootstrap.workers import wake_relay_on_commit

    wake_relay_on_commit()


def run_supervisor_command(_args: argparse.Namespace, _io, _session_factory=None) -> int:
    """``app worker``: the whole worker role until SIGTERM or Ctrl+C (step 1.7a, decision 7).

    Relay and orchestrator run as threads (one active in the whole instance,
    by their locks) and the jobs in child processes. Several worker containers
    can run against the same NATS and MySQL.
    """
    from app.bootstrap.settings_sections import register_settings_sections
    from app.bootstrap.workers import run_supervisor
    from app.shared.infrastructure.logging import set_worker_name

    register_settings_sections()
    set_worker_name("supervisor")
    _wake_relay_on_commit()
    stop = threading.Event()
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, lambda *_: stop.set())
    run_supervisor(stop)
    return 0


def run_orchestrator_command(_args: argparse.Namespace, _io, _session_factory=None) -> int:
    """``app worker orchestrator``: run the orchestrator until SIGTERM or Ctrl+C (step 1.6a).

    Several can run: the lock picks the active one and the rest wait as standby.
    """
    from app.bootstrap.settings_sections import register_settings_sections
    from app.modules.orchestration.wiring import run_orchestrator
    from app.shared.infrastructure.logging import set_worker_name

    register_settings_sections()
    set_worker_name("orchestrator")
    _wake_relay_on_commit()
    stop = threading.Event()
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, lambda *_: stop.set())
    run_orchestrator(stop)
    return 0


def run_jobs_command(_args: argparse.Namespace, _io, session_factory=None) -> int:
    """``app worker jobs``: run orders from the JOBS queue until SIGTERM or Ctrl+C (step 1.6b).

    Several can run and share the work; each takes one job at a time.
    """
    from app.bootstrap.messaging import job_alive_seconds, job_heartbeat_seconds, job_routes
    from app.bootstrap.settings_sections import register_settings_sections
    from app.shared.infrastructure.db.session import SessionLocal
    from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
    from app.shared.infrastructure.logging import set_worker_name
    from app.shared.infrastructure.messaging.jobs import JobRunner
    from app.shared.wiring import get_event_bus, maintenance_on

    register_settings_sections()
    set_worker_name("jobs")
    _wake_relay_on_commit()
    stop = threading.Event()
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, lambda *_: stop.set())
    bus = get_event_bus()
    from app.bootstrap.workers import max_jobs_in_flight

    runner = JobRunner(
        session_factory or SessionLocal,
        bus,
        job_routes(),
        SqlAlchemyUnitOfWork,
        job_heartbeat_seconds,
        max_in_flight=max_jobs_in_flight,  # same consumer as the supervisor's children: same limits
        alive_seconds=job_alive_seconds,
        paused=maintenance_on,
    )
    try:
        runner.run(stop)
    finally:
        bus.close()
    return 0


def register_commands(subparsers: argparse._SubParsersAction) -> None:
    worker = subparsers.add_parser(
        "worker",
        help="Run the worker role (the supervisor), or one of its pieces for debugging.",
        description="Without a piece: run the supervisor (relay, orchestrator and job runner processes). "
        "Stops with SIGTERM or Ctrl+C.",
    )
    worker.set_defaults(handler=run_supervisor_command)
    pieces = worker.add_subparsers(dest="piece", metavar="<piece>", required=False)
    relay = pieces.add_parser(
        "relay",
        help="Publish the outbox to NATS (one active instance; the rest wait).",
        description="Publish the outbox to NATS in order. Stops with SIGTERM or Ctrl+C.",
    )
    relay.set_defaults(handler=run_relay_command)
    orchestrator = pieces.add_parser(
        "orchestrator",
        help="Run the flows: react to events and send orders (one active instance; the rest wait).",
        description="Run the orchestrator. Stops with SIGTERM or Ctrl+C.",
    )
    orchestrator.set_defaults(handler=run_orchestrator_command)
    jobs = pieces.add_parser(
        "jobs",
        help="Run orders from the jobs queue (several can share the work).",
        description="Run the job runner. Stops with SIGTERM or Ctrl+C.",
    )
    jobs.set_defaults(handler=run_jobs_command)
