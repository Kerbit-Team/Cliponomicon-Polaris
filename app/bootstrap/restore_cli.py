"""``app restore`` and ``app maintenance`` (B-080, decision 38c): they join backups, orchestration, NATS and Alembic.

Run in the worker container, which sees the destination folders. Answers of 2026-12-08 in
``docs/plans/archive/2026-12-01-copias-seguridad.md``.
"""

import argparse
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from app.modules.accounts.entrypoints.cli import CommandError, ConsoleIO

if TYPE_CHECKING:
    from app.modules.backups.domain.restore import RestorePlan, TargetChanges
    from app.shared.domain.maintenance import MaintenanceSwitch

SETTLE_SECONDS = 10.0  # longer than a worker takes to see the mark (its watch reads it every 2 s)
WAIT_SECONDS = 5.0
REPORT_EVERY_SECONDS = 30.0
UNFINISHED = (
    "La instancia sigue en mantenimiento. Revisa el error y repite `app restore`; para abrirla tal como está, "
    "`app maintenance off`."
)

Progress = Callable[[int, int], None]


@dataclass
class RestoreSteps:
    """What ``run_restore`` calls, so tests can follow the order without NATS, MySQL or folders."""

    prepare: Callable[[str, Progress], "RestorePlan"]
    instance_name: Callable[[], str]
    database_destination: Callable[[], str | None]
    switch: "MaintenanceSwitch"
    jobs_in_flight: Callable[[], int]
    running_jobs: Callable[[], list[str]]
    backup_current: Callable[[], str | None]
    load_database: Callable[[str], None]
    restore_videos: Callable[["RestorePlan", Progress], "TargetChanges"]
    migrate: Callable[[], None]
    purge_queues: Callable[[], None]
    read_record: Callable[[], object | None] = lambda: None
    put_back_record: Callable[[object | None, "RestorePlan"], None] = lambda _record, _plan: None
    now: Callable[[], datetime] = lambda: datetime.now(UTC)
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic


def run_restore(path: str, steps: RestoreSteps, io: ConsoleIO) -> int:
    """Restore the copy at ``path``: check, confirm, maintenance on, wait, save, load, migrate, maintenance off.

    Why it exists:
        Decision 38c and the answers of 2026-12-08. Nothing is touched until
        every checksum matches and the instance name is typed. Maintenance
        goes on before the jobs in progress are waited for, so none starts
        meanwhile; Ctrl+C while waiting turns it off again. The copy of the
        current database is made with maintenance on, so it is consistent,
        and if it fails nothing has been touched yet. The backups record read
        before loading is put back after migrating, so the list of copies
        matches the destinations. From loading the dump on, a failure leaves
        maintenance on: the instance is half restored.

    Raises:
        CommandError: the copy is not whole, the name does not match, or maintenance cannot be turned on.
    """
    from app.modules.backups.domain.model import BackupKind
    from app.modules.backups.domain.restore import RestoreError
    from app.shared.domain.maintenance import MaintenanceState, MaintenanceUnavailableError

    out = io.stdout
    print(f"Comprobando la copia {path} …", file=out)
    try:
        plan = steps.prepare(path, _progress(io, "Comprobados"))
    except RestoreError as error:
        raise CommandError(f"{error}. No se ha tocado nada.") from error

    instance = steps.instance_name()
    destination = steps.database_destination()
    _summary(plan, instance, destination, io)
    answer = io.prompt(f"Para restaurar, escribe el nombre de la instancia ({instance}): ").strip()
    if answer != instance:
        raise CommandError("El nombre no coincide. No se ha tocado nada.")

    try:
        steps.switch.turn_on(MaintenanceState(since=steps.now(), reason=f"app restore {path}"))
    except MaintenanceUnavailableError as error:
        raise CommandError(f"No se pudo activar el mantenimiento en NATS ({error}). No se ha tocado nada.") from error
    print("Mantenimiento activado: la API responde 503 y los workers no cogen trabajos nuevos.", file=out)

    try:
        _wait_for_jobs(steps, io)
        if destination is not None:
            print(f"Guardando una copia de la base actual en «{destination}» …", file=out)
            saved = steps.backup_current()
            if saved is None:
                raise CommandError("Otra copia de la base estaba en marcha: no se pudo guardar la actual")
            print(f"  Guardada: {saved}", file=out)
        record = steps.read_record()
    except BaseException as error:
        _leave_maintenance(steps, io)
        print("No se ha tocado nada.", file=io.stderr)
        if isinstance(error, (KeyboardInterrupt, CommandError)):
            raise
        raise CommandError(f"{type(error).__name__}: {error}") from error

    try:
        print("Cargando la base de la copia …", file=out)
        steps.load_database(plan.database)
        if plan.kind == BackupKind.VIDEOS:
            print("Restaurando los vídeos …", file=out)
            changes = steps.restore_videos(plan, _progress(io, "Vídeos"))
            print(
                f"  Copiados {len(changes.to_copy)}, borrados {len(changes.to_delete)}, sin cambios {changes.unchanged}.",
                file=out,
            )
        print("Aplicando las migraciones …", file=out)
        steps.migrate()
        steps.put_back_record(record, plan)
        print("Descartando los mensajes de NATS de antes de restaurar …", file=out)
        steps.purge_queues()
    except BaseException as error:
        print(f"La restauración no terminó: {type(error).__name__}: {error}", file=io.stderr)
        print(UNFINISHED, file=io.stderr)
        if isinstance(error, KeyboardInterrupt):
            raise
        return 1

    if _leave_maintenance(steps, io):
        print("Restaurada. Mantenimiento desactivado: la instancia vuelve a funcionar.", file=out)
        return 0
    print("Restaurada, pero el mantenimiento sigue activo: desactívalo con `app maintenance off`.", file=io.stderr)
    return 1


def _summary(plan: "RestorePlan", instance: str, destination: str | None, io: ConsoleIO) -> None:
    from app.modules.backups.domain.model import BackupKind

    out = io.stdout
    videos = plan.kind == BackupKind.VIDEOS
    print("", file=out)
    print(f"Copia: {'vídeos y su base' if videos else 'base de datos'}, del {plan.created_at}", file=out)
    print(f"  {plan.path}", file=out)
    if videos:
        print(f"  {len(plan.chain)} copia(s) de la cadena, {len(plan.files)} ficheros, {_size(plan.files_bytes)}", file=out)
    print("Checksums: correctos.", file=out)
    if plan.instance != instance:
        print(f"Aviso: la copia es de la instancia «{plan.instance}» y esta es «{instance}».", file=out)
    print("", file=out)
    print("Se perderá:", file=out)
    print("  - La base de datos actual entera: se sustituye por la de la copia.", file=out)
    if videos:
        print("  - Los vídeos que no están en la copia: la carpeta queda como en la copia.", file=out)
        print("    Los vídeos actuales no se copian antes.", file=out)
    else:
        print("Los vídeos no se tocan: los ficheros subidos después de la copia quedan sin su clip.", file=out)
    if destination is not None:
        print(f"Antes se guarda una copia de la base actual en «{destination}».", file=out)
    else:
        print("No hay destino para la base: no se guarda una copia del estado actual.", file=out)
    print("", file=out)


def _wait_for_jobs(steps: RestoreSteps, io: ConsoleIO) -> None:
    """Wait until no job is in progress; the first look waits until every worker has seen the mark."""
    steps.sleep(SETTLE_SECONDS)
    reported_at: float | None = None
    while True:
        busy = steps.jobs_in_flight()
        if busy == 0:
            return
        if reported_at is None or steps.clock() - reported_at >= REPORT_EVERY_SECONDS:
            reported_at = steps.clock()
            print(f"Esperando a que terminen {busy} trabajo(s) en marcha (Ctrl+C cancela):", file=io.stdout)
            for line in steps.running_jobs():
                print(f"  {line}", file=io.stdout)
        steps.sleep(WAIT_SECONDS)


def _leave_maintenance(steps: RestoreSteps, io: ConsoleIO) -> bool:
    from app.shared.domain.maintenance import MaintenanceUnavailableError

    try:
        steps.switch.turn_off()
    except MaintenanceUnavailableError as error:
        print(f"No se pudo desactivar el mantenimiento ({error}): usa `app maintenance off`.", file=io.stderr)
        return False
    print("Mantenimiento desactivado.", file=io.stdout)
    return True


def _progress(io: ConsoleIO, label: str) -> Progress:
    """Prints at every tenth of the way, so a copy of thousands of files does not flood the terminal."""
    shown = {"tenth": -1}

    def report(done: int, total: int) -> None:
        if total <= 0:
            return
        tenth = done * 10 // total
        if tenth != shown["tenth"]:
            shown["tenth"] = tenth
            print(f"  {label}: {done}/{total}", file=io.stdout)

    return report


def _size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024:
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


# --- the real pieces ----------------------------------------------------------------


def real_steps() -> RestoreSteps:
    import app.bootstrap.models  # noqa: F401 (registers every model)
    from app.bootstrap.settings_sections import register_settings_sections
    from app.modules.backups import wiring as backups
    from app.shared.wiring import get_event_bus, get_maintenance_switch

    register_settings_sections()
    services = backups.restore_services()
    bus = get_event_bus()

    def prepare(path: str, progress: Progress):
        return services.prepare.execute(path, _recorded_checksum(path), progress)

    def backup_current() -> str | None:
        copy = backups.backup_current_database()
        return copy.path if copy is not None else None

    def load_database(source: str) -> None:
        from pathlib import Path

        services.tool.load(Path(source))

    def restore_videos(plan, progress):
        return services.videos.execute(plan, services.video_root, services.video_folders, progress)

    return RestoreSteps(
        prepare=prepare,
        instance_name=backups.instance_name,
        database_destination=_database_destination,
        switch=get_maintenance_switch(),
        jobs_in_flight=lambda: _jobs_in_flight(bus),
        running_jobs=_running_jobs,
        backup_current=backup_current,
        load_database=load_database,
        restore_videos=restore_videos,
        migrate=_migrate,
        purge_queues=lambda: _purge_queues(bus),
        read_record=_read_record,
        put_back_record=backups.put_back_backup_record,
    )


def _recorded_checksum(path: str) -> str | None:
    """From the record, if the current database still has it; a lost database is no reason to stop."""
    from sqlalchemy.exc import SQLAlchemyError

    from app.modules.backups.wiring import recorded_checksum

    try:
        return recorded_checksum(path)
    except SQLAlchemyError:
        return None


def _read_record():
    """The current backups record; None when the database cannot give it (lost), so the copy's record stays."""
    from sqlalchemy.exc import SQLAlchemyError

    from app.modules.backups.wiring import read_backup_record

    try:
        return read_backup_record()
    except SQLAlchemyError:
        return None


def _database_destination() -> str | None:
    from sqlalchemy.exc import SQLAlchemyError

    from app.modules.backups.wiring import database_destination_name

    try:
        return database_destination_name()
    except SQLAlchemyError:
        return None


def _jobs_in_flight(bus) -> int:
    from app.shared.domain.messaging import JOBS_STREAM
    from app.shared.infrastructure.messaging.jobs import CONSUMER

    backlog = bus.backlog(JOBS_STREAM, CONSUMER)
    return backlog.in_flight if backlog is not None else 0


def _running_jobs() -> list[str]:
    """The steps whose order is out, as «flow · step»: what the workers are busy with."""
    from app.modules.orchestration.domain.model import FlowStatus, StepStatus
    from app.modules.orchestration.infrastructure.repository import SqlAlchemyFlowRepository
    from app.shared.infrastructure.db.session import SessionLocal

    with SessionLocal() as session:
        flows, _total = SqlAlchemyFlowRepository(session).find(status=FlowStatus.RUNNING, limit=200)
    return [
        f"{flow.flow_type} · {step.name}"
        for flow in flows
        for step in flow.steps
        if step.status == StepStatus.DISPATCHED
    ]


def _migrate() -> None:
    from pathlib import Path

    from alembic import command
    from alembic.config import Config

    root = Path(__file__).resolve().parents[2]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "migrations"))
    command.upgrade(config, "head")


def _purge_queues(bus) -> None:
    from app.shared.domain.messaging import EVENTS_STREAM, JOBS_STREAM

    bus.purge(JOBS_STREAM)
    bus.purge(EVENTS_STREAM)


# --- commands -----------------------------------------------------------------------


def _restore_command(args: argparse.Namespace, io: ConsoleIO, _session_factory=None) -> int:
    return run_restore(args.path, real_steps(), io)


def run_maintenance(action: str, switch: "MaintenanceSwitch", io: ConsoleIO, now: Callable[[], datetime]) -> int:
    from app.shared.domain.maintenance import MaintenanceState, MaintenanceUnavailableError

    try:
        if action == "on":
            switch.turn_on(MaintenanceState(since=now(), reason="app maintenance on"))
            print("Mantenimiento activado: la API responde 503 y los workers no cogen trabajos nuevos.", file=io.stdout)
        elif action == "off":
            switch.turn_off()
            print("Mantenimiento desactivado.", file=io.stdout)
        else:
            state = switch.state()
            if state is None:
                print("Mantenimiento: desactivado.", file=io.stdout)
            else:
                print(f"Mantenimiento: activado desde {state.since:%Y-%m-%d %H:%M:%S} ({state.reason}).", file=io.stdout)
    except MaintenanceUnavailableError as error:
        raise CommandError(f"NATS no responde: {error}") from error
    return 0


def _maintenance_command(args: argparse.Namespace, io: ConsoleIO, _session_factory=None) -> int:
    from app.shared.wiring import get_maintenance_switch

    return run_maintenance(args.action, get_maintenance_switch(), io, lambda: datetime.now(UTC))


def register_commands(subparsers) -> None:
    restore = subparsers.add_parser(
        "restore",
        help="Restore a backup copy by its path (run it in the worker container).",
        description=(
            "Checks the copy's checksums, asks for the instance name, turns maintenance on, waits for the jobs in "
            "progress, saves the current database, loads the copy (and its videos), migrates and turns maintenance off."
        ),
    )
    restore.add_argument("path", help="The copy's path, as «Copias de seguridad» shows it.")
    restore.set_defaults(handler=_restore_command)

    maintenance = subparsers.add_parser(
        "maintenance",
        help="Turn maintenance mode on or off, or show it.",
        description="While it is on, the API answers 503 and the workers take no new jobs.",
    )
    maintenance.add_argument("action", choices=("on", "off", "status"))
    maintenance.set_defaults(handler=_maintenance_command)
