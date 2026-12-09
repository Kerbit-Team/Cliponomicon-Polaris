"""The supervisor's pieces, joined with the settings (step 1.7a).

The supervisor and its pool live in ``app.shared``, which cannot read settings;
bootstrap reads them and passes them in, as for the relay.
"""

import threading

from pydantic import model_validator

from app.modules.settings.public import Field, SettingsSection, read_settings
from app.shared.domain.workers import SupervisorConfig


class SupervisorSettings(SettingsSection):
    """How many job runner processes a worker container keeps (decision 20)."""

    section_key = "supervisor"
    section_title = "Supervisor"

    min_processes: int = Field(1, ge=1, le=64, title="Procesos mínimos", description="Mínimo de procesos de trabajo.")
    max_processes: int = Field(
        0,
        ge=0,
        le=64,
        title="Procesos máximos",
        description="Máximo de procesos de trabajo. 0: automático (núcleos − 1, al menos 1).",
    )
    idle_minutes: int = Field(
        2, ge=1, le=120, title="Inactividad (min)", description="Minutos sin trabajo antes de quitar un proceso."
    )
    memory_limit_percent: int = Field(
        85,
        ge=50,
        le=100,
        title="Tope de memoria (%)",
        description="Por encima no se añaden procesos.",
    )
    cooldown_seconds: int = Field(
        15, ge=1, le=600, title="Entre cambios (s)", description="Espera entre cambios de procesos."
    )
    shutdown_grace_minutes: int = Field(
        5,
        ge=0,
        le=60,
        title="Apagado (min)",
        description="Espera del apagado: tiempo para que terminen los trabajos en curso al parar; los que no, vuelven a la cola.",
    )
    nice: int = Field(
        10,
        ge=0,
        le=19,
        title="Prioridad (nice)",
        description="De los procesos de trabajo. Más alto: menos prioridad.",
    )
    heartbeat_seconds: int = Field(
        10,
        ge=2,
        le=300,
        title="Latido (s)",
        description="Del supervisor: cada cuánto anota su estado en la lista «Workers» de «Estado».",
    )
    down_after_seconds: int = Field(
        30,
        ge=5,
        le=3600,
        title="Caído tras (s)",
        description="Sin latido durante este tiempo, el worker se da por caído. Debe ser mayor que el latido.",
    )
    node_retention_hours: int = Field(
        24,
        ge=1,
        le=720,
        title="Retención (h)",
        description="Horas que se guardan los workers parados o caídos.",
    )

    @model_validator(mode="after")
    def _max_not_below_min(self):
        if self.max_processes and self.max_processes < self.min_processes:
            raise ValueError("El máximo de procesos no puede ser menor que el mínimo")
        if self.down_after_seconds <= self.heartbeat_seconds:
            raise ValueError("El tiempo para dar un worker por caído debe ser mayor que su latido")
        return self


def supervisor_config() -> SupervisorConfig:
    current = read_settings(SupervisorSettings)
    return SupervisorConfig(
        min_processes=current.min_processes,
        max_processes=current.max_processes,
        idle_seconds=current.idle_minutes * 60,
        memory_limit_percent=current.memory_limit_percent,
        cooldown_seconds=current.cooldown_seconds,
        shutdown_grace_seconds=current.shutdown_grace_minutes * 60,
        nice=current.nice,
        heartbeat_seconds=current.heartbeat_seconds,
        node_retention_seconds=current.node_retention_hours * 3600,
    )


def node_down_after_seconds() -> int:
    return read_settings(SupervisorSettings).down_after_seconds


def max_jobs_in_flight() -> int:
    """The consumer hands out at most as many jobs as the crew can grow to (step 1.7b).

    With several worker containers they share one consumer, so this caps the
    whole instance at one container's maximum. Devops sizes the containers
    alike; a per-container limit would need a consumer per container.
    """
    from app.shared.infrastructure.workers.resources import ContainerResources

    return supervisor_config().resolved_max(ContainerResources().cpu_count())


def wake_relay_on_commit() -> None:
    """Processes that write to the outbox wake the relay, as the API does; otherwise each hop waits for its poll."""
    from app.bootstrap.messaging import signal_relay
    from app.shared.infrastructure.messaging.outbox import set_outbox_notifier

    set_outbox_notifier(signal_relay)


def run_job_runner_child(stop, number: int, busy) -> None:
    """The body of each child process (``spawn``: it starts from a clean interpreter).

    Why it exists:
        A spawned child imports the app anew, so it sets up what the ``app``
        command did in the parent: logging, settings sections, models and the
        relay notifier. It has its own bus connection and database pool.
    """
    import app.bootstrap.models  # noqa: F401
    from app.bootstrap.messaging import job_alive_seconds, job_heartbeat_seconds, job_routes
    from app.bootstrap.settings_sections import register_settings_sections
    from app.shared.infrastructure.db.session import SessionLocal
    from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
    from app.shared.infrastructure.logging import configure_logging, set_worker_name
    from app.shared.infrastructure.messaging.jobs import JobRunner
    from app.shared.wiring import get_event_bus, maintenance_on

    configure_logging()
    register_settings_sections()
    set_worker_name(f"jobs-{number}")
    wake_relay_on_commit()
    bus = get_event_bus()
    try:
        JobRunner(
            SessionLocal,
            bus,
            job_routes(),
            SqlAlchemyUnitOfWork,
            job_heartbeat_seconds,
            on_busy=lambda working: setattr(busy, "value", int(working)),
            max_in_flight=max_jobs_in_flight,
            alive_seconds=job_alive_seconds,
            paused=maintenance_on,
        ).run(stop)
    finally:
        bus.close()


def node_name() -> str:
    """This supervisor in logs, events and «Estado»: the container's hostname and a short random part."""
    import socket
    from uuid import uuid4

    return f"{socket.gethostname()}-{uuid4().hex[:6]}"


def worker_event_announcer(session_factory):
    """Writes each ``worker.*`` event to the outbox on its own transaction (decision 15)."""
    from uuid import uuid4

    from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
    from app.shared.infrastructure.messaging.outbox import SqlAlchemyOutbox

    def announce(event) -> None:
        with session_factory() as session:
            SqlAlchemyOutbox(session).add(event, correlation_id=str(uuid4()))
            SqlAlchemyUnitOfWork(session).commit()

    return announce


def worker_node_heartbeat(session_factory):
    """Notes each heartbeat in ``worker_nodes`` and forgets old nodes, on its own transaction."""
    from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
    from app.shared.infrastructure.workers.nodes import SqlAlchemyWorkerNodes

    def beat(note, forget_before) -> None:
        with session_factory() as session:
            nodes = SqlAlchemyWorkerNodes(session)
            nodes.save(note)
            nodes.forget_before(forget_before)
            SqlAlchemyUnitOfWork(session).commit()

    return beat


def build_supervisor():
    """The real supervisor: relay and orchestrator as threads on one bus, job runners as processes."""
    import socket

    from app.bootstrap.messaging import relay_config
    from app.modules.orchestration.wiring import orchestrator_service
    from app.shared.domain.messaging import JOBS_STREAM
    from app.shared.infrastructure.db.session import SessionLocal
    from app.shared.infrastructure.messaging.jobs import CONSUMER as JOBS_CONSUMER
    from app.shared.infrastructure.messaging.relay import OutboxRelay
    from app.shared.infrastructure.workers.process_pool import ProcessWorkerPool
    from app.shared.infrastructure.workers.resources import ContainerResources
    from app.shared.infrastructure.workers.supervisor import Piece, Supervisor
    from app.shared.wiring import get_distributed_lock, get_event_bus, maintenance_on

    bus = get_event_bus()
    lock = get_distributed_lock()
    relay = OutboxRelay(SessionLocal, bus, lock, relay_config, paused=maintenance_on)
    orchestrator = orchestrator_service(bus, lock)
    pool = ProcessWorkerPool(
        run_job_runner_child, nice=lambda: supervisor_config().nice
    )
    pieces = [Piece("outbox_relay", relay.run), Piece("orchestrator", orchestrator.run)]
    supervisor = Supervisor(
        pool,
        pieces,
        supervisor_config,
        backlog=lambda: bus.backlog(JOBS_STREAM, JOBS_CONSUMER),
        resources=ContainerResources(),
        announce=worker_event_announcer(SessionLocal),
        node=node_name(),
        hostname=socket.gethostname(),
        heartbeat=worker_node_heartbeat(SessionLocal),
        paused=maintenance_on,
    )
    return supervisor, bus


def run_supervisor(stop: threading.Event) -> None:
    supervisor, bus = build_supervisor()
    try:
        supervisor.run(stop)
    finally:
        bus.close()
