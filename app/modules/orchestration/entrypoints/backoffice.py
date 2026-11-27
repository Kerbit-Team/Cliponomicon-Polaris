"""Backoffice screens of orchestration: flows, dead flows and scheduled tasks (step 1.6d, decision 23)."""

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Annotated
from zoneinfo import ZoneInfo

from mateu_ui.uidl import (
    Editable,
    Filterable,
    Help,
    Label,
    Listing,
    ListingData,
    Message,
    Navigable,
    ReadOnly,
    SearchRequest,
    UserFacingException,
    eyes_only,
    list_toolbar_button,
    title,
    ui,
)

from app.modules.orchestration.application.errors import FlowNotFoundError, FlowStateError, ScheduleNotFoundError
from app.modules.orchestration.application.operations import ScheduledTask
from app.modules.orchestration.domain.model import Flow, FlowStatus, StepStatus
from app.modules.orchestration.domain.schedules import (
    Frequency,
    InvalidCronError,
    MissedRun,
    SimpleSchedule,
    describe_cron,
    from_cron,
    to_cron,
)
from app.shared.domain.actor import Role
from app.shared.entrypoints.backoffice import backoffice_actor, require_super_admin

FLOWS_ROUTE = "flows"
DEAD_FLOWS_ROUTE = "dead-flows"
TASKS_ROUTE = "scheduled-tasks"
ADMIN_ROLES = [Role.ADMIN.value, Role.SUPER_ADMIN.value]

FLOW_STATUS_LABELS = {
    FlowStatus.RUNNING: "En curso",
    FlowStatus.COMPLETED: "Completado",
    FlowStatus.DEAD: "Muerto",
    FlowStatus.CANCELLED: "Cancelado",
    FlowStatus.DISCARDED: "Descartado",
}
STEP_STATUS_LABELS = {
    StepStatus.PENDING: "Por hacer",
    StepStatus.DISPATCHED: "Enviado",
    StepStatus.WAITING: "Esperando reintento",
    StepStatus.SUCCEEDED: "Hecho",
    StepStatus.DEAD: "Muerto",
    StepStatus.CANCELLED: "Cancelado",
    StepStatus.DISCARDED: "Descartado",
}


def _open_services():
    # Imported here so this module can be imported (and its views registered) without a database.
    from app.modules.orchestration.wiring import open_orchestration_services

    return open_orchestration_services()


def _timezone() -> str:
    from app.modules.orchestration.public import OrchestrationSettings
    from app.modules.settings.public import read_settings

    return read_settings(OrchestrationSettings).timezone


def _when(value: datetime | None, zone: str = "UTC") -> str:
    """Stored dates are naive UTC; the screens show them on the instance clock."""
    if value is None:
        return ""
    return value.replace(tzinfo=UTC).astimezone(ZoneInfo(zone)).strftime("%Y-%m-%d %H:%M:%S")


def _current_step(flow: Flow):
    """The step that stopped or is running, else the last one."""
    for step in flow.steps:
        if step.status not in (StepStatus.SUCCEEDED, StepStatus.PENDING):
            return step
    pending = [step for step in flow.steps if step.status == StepStatus.PENDING]
    return pending[0] if pending else flow.steps[-1]


# ---------------------------------------------------------------- flows


class FlowStatusChoice(Enum):
    RUNNING = "running"
    COMPLETED = "completed"
    DEAD = "dead"
    CANCELLED = "cancelled"
    DISCARDED = "discarded"

    def __str__(self) -> str:
        return FLOW_STATUS_LABELS[FlowStatus(self.value)]


@dataclass
class FlowRow:
    id: str = ""
    flow_type: Annotated[str, Label("Flujo")] = ""
    status: Annotated[str, Label("Estado")] = ""
    step: Annotated[str, Label("Paso")] = ""
    attempts: Annotated[int, Label("Intentos")] = 0
    error: Annotated[str, Label("Último error")] = ""
    created: Annotated[str, Label("Creado")] = ""
    updated: Annotated[str, Label("Actualizado")] = ""


@dataclass
class FlowFilters:
    status: Annotated[FlowStatusChoice | None, Label("Estado")] = None
    flow_type: Annotated[str, Label("Flujo")] = ""


@dataclass
class StepRow:
    position: Annotated[int, Label("Orden")] = 0
    name: Annotated[str, Label("Paso")] = ""
    status: Annotated[str, Label("Estado")] = ""
    attempts: Annotated[int, Label("Intentos")] = 0
    dispatched: Annotated[str, Label("Enviado")] = ""
    next_attempt: Annotated[str, Label("Próximo intento")] = ""
    finished: Annotated[str, Label("Terminado")] = ""
    error: Annotated[str, Label("Último error")] = ""


@title("Flujo")
@dataclass
class FlowDetail:
    id: Annotated[str, Label("Id")] = ""
    flow_type: Annotated[str, Label("Flujo")] = ""
    status: Annotated[str, Label("Estado")] = ""
    correlation: Annotated[str, Label("Cadena (correlation id)")] = ""
    created: Annotated[str, Label("Creado")] = ""
    updated: Annotated[str, Label("Actualizado")] = ""
    finished: Annotated[str, Label("Terminado")] = ""
    context: Annotated[str, Label("Datos")] = ""
    steps: Annotated[list[StepRow], Label("Pasos")] = field(default_factory=list)


def _flow_row(flow: Flow, zone: str) -> FlowRow:
    step = _current_step(flow)
    return FlowRow(
        id=flow.id,
        flow_type=flow.flow_type,
        status=FLOW_STATUS_LABELS[flow.status],
        step=f"{step.name} ({STEP_STATUS_LABELS[step.status]})",
        attempts=step.attempts,
        error=(step.last_error or "")[:200],
        created=_when(flow.created_at, zone),
        updated=_when(flow.updated_at, zone),
    )


def _flow_detail(flow: Flow, zone: str) -> FlowDetail:
    return FlowDetail(
        id=flow.id,
        flow_type=flow.flow_type,
        status=FLOW_STATUS_LABELS[flow.status],
        correlation=flow.correlation_id,
        created=_when(flow.created_at, zone),
        updated=_when(flow.updated_at, zone),
        finished=_when(flow.finished_at, zone),
        context=json.dumps(flow.context, ensure_ascii=False, indent=2, sort_keys=True),
        steps=[
            StepRow(
                position=step.position + 1,
                name=step.name,
                status=STEP_STATUS_LABELS[step.status],
                attempts=step.attempts,
                dispatched=_when(step.dispatched_at, zone),
                next_attempt=_when(step.next_attempt_at, zone),
                finished=_when(step.finished_at, zone),
                error=step.last_error or "",
            )
            for step in flow.steps
        ],
    )


def _search_flows(request: SearchRequest, status: FlowStatus | None, flow_type: str | None) -> ListingData:
    pageable = request.pageable
    backoffice_actor()
    zone = _timezone()
    with _open_services() as services:
        page = services.list_flows.execute(
            status=status, flow_type=flow_type, limit=pageable.size, offset=pageable.page * pageable.size
        )
    return ListingData(rows=[_flow_row(flow, zone) for flow in page.items], total_elements=page.total)


def _view_flow(flow_id) -> FlowDetail:
    backoffice_actor()
    zone = _timezone()
    with _open_services() as services:
        try:
            flow = services.get_flow.execute(str(flow_id))
        except FlowNotFoundError:
            raise UserFacingException("Ese flujo ya no existe.") from None
    return _flow_detail(flow, zone)


def _act_on_flows(rows: list[FlowRow], action: str, done_label: str, what: str) -> Message:
    """Apply one action to each selected flow; one that cannot be changed does not stop the others."""
    actor = backoffice_actor()
    require_super_admin(actor, what)
    done, problems = 0, []
    with _open_services() as services:
        move = getattr(services.manage_flows, action)
        for row in rows:
            try:
                move(row.id, actor)
                done += 1
            except FlowNotFoundError:
                problems.append(f"{row.id} (ya no existe)")
            except FlowStateError:
                problems.append(f"{row.id} (su estado cambió)")
    if problems:
        raise UserFacingException(f"{done_label}: {done}. No se pudo con: " + ", ".join(problems) + ".")
    return Message(f"{done_label}: {done}.")


@ui(FLOWS_ROUTE)
@title("Flujos")
@eyes_only(roles=ADMIN_ROLES)
class FlowsListing(Listing[FlowRow], Filterable[FlowFilters], Navigable[FlowDetail, str]):
    """Every flow, newest first; a running one can be cancelled (super admins)."""

    def search(self, request: SearchRequest, http=None) -> ListingData:
        form = self.filters(request)
        status = getattr(form, "status", None)
        flow_type = (getattr(form, "flow_type", "") or "").strip() or None
        return _search_flows(request, FlowStatus(FlowStatusChoice(status).value) if status else None, flow_type)

    def view(self, id, http=None) -> FlowDetail:
        return _view_flow(id)

    @list_toolbar_button("Cancelar", confirmation_required=True)
    def cancel(self, rows: list[FlowRow]):
        """Only running flows; a job already running finishes, but nothing else is sent."""
        return _act_on_flows(rows, "cancel", "Cancelados", "cancelar flujos")


@ui(DEAD_FLOWS_ROUTE)
@title("Flujos muertos")
@eyes_only(roles=ADMIN_ROLES)
class DeadFlowsListing(Listing[FlowRow], Navigable[FlowDetail, str]):
    """Flows that ran out of retries or failed for good: retry them or give up (super admins)."""

    def search(self, request: SearchRequest, http=None) -> ListingData:
        return _search_flows(request, FlowStatus.DEAD, None)

    def view(self, id, http=None) -> FlowDetail:
        return _view_flow(id)

    @list_toolbar_button("Reintentar", confirmation_required=True)
    def retry(self, rows: list[FlowRow]):
        """The dead step starts again, with all its attempts."""
        return _act_on_flows(rows, "retry", "Reintentados", "reintentar flujos")

    @list_toolbar_button("Descartar", confirmation_required=True)
    def discard(self, rows: list[FlowRow]):
        return _act_on_flows(rows, "discard", "Descartados", "descartar flujos")


# ---------------------------------------------------------------- scheduled tasks


class FrequencyChoice(Enum):
    DAILY = "daily"
    EVERY_HOURS = "every_hours"

    def __str__(self) -> str:
        return {"daily": "Cada día", "every_hours": "Cada N horas"}[self.value]


class MissedChoice(Enum):
    RUN_ON_START = "run_on_start"
    SKIP = "skip"

    def __str__(self) -> str:
        return {"run_on_start": "Lanzar al iniciar", "skip": "Saltar"}[self.value]


class EveryHoursChoice(Enum):
    H1 = 1
    H2 = 2
    H3 = 3
    H4 = 4
    H6 = 6
    H8 = 8
    H12 = 12

    def __str__(self) -> str:
        return "1 hora" if self.value == 1 else f"{self.value} horas"



@dataclass
class TaskRow:
    id: str = ""
    title: Annotated[str, Label("Tarea")] = ""
    when: Annotated[str, Label("Cuándo")] = ""
    missed: Annotated[str, Label("Si se pierde la hora")] = ""
    next_run: Annotated[str, Label("Próxima")] = ""
    last_run: Annotated[str, Label("Última")] = ""
    result: Annotated[str, Label("Resultado")] = ""


@title("Tarea programada")
@dataclass
class TaskEditor:
    id: Annotated[str, ReadOnly(), Label("Tarea")] = ""
    current: Annotated[str, ReadOnly(), Label("Ahora")] = ""
    frequency: Annotated[FrequencyChoice, Label("Frecuencia")] = FrequencyChoice.DAILY
    hour: Annotated[int, Label("Hora (0-23)"), Help("Solo para «Cada día».")] = 3
    minute: Annotated[int, Label("Minuto (0-59)")] = 0
    every_hours: Annotated[EveryHoursChoice, Label("Cada cuántas horas"), Help("Solo para «Cada N horas».")] = (
        EveryHoursChoice.H6
    )
    missed: Annotated[MissedChoice, Label("Si se pierde la hora")] = MissedChoice.RUN_ON_START


def _task_row(task: ScheduledTask, zone: str) -> TaskRow:
    if task.last_flow_status is not None:
        result = FLOW_STATUS_LABELS[task.last_flow_status]
    elif task.last_run_at is not None:
        result = "Flujo ya purgado"
    else:
        result = "Nunca se ha ejecutado"
    return TaskRow(
        id=task.name,
        title=task.title,
        when=f"{describe_cron(task.cron)} ({zone})",
        missed=str(MissedChoice(task.missed.value)),
        next_run=_when(task.next_run_at, zone) or "Sin programar (cron no válido)",
        last_run=_when(task.last_run_at, zone),
        result=result,
    )


def _enum_value(choice_type, value):
    """Mateu may hand back the enum or its raw value."""
    return value.value if isinstance(value, Enum) else choice_type(value).value


@ui(TASKS_ROUTE)
@title("Tareas programadas")
@eyes_only(roles=ADMIN_ROLES)
class ScheduledTasksListing(Listing[TaskRow], Editable[TaskEditor, str]):
    """When each task runs and how it went; super admins change the time or run it now."""

    def search(self, request: SearchRequest, http=None) -> ListingData:
        backoffice_actor()
        zone = _timezone()
        with _open_services() as services:
            tasks = services.list_tasks.execute()
        return ListingData.of([_task_row(task, zone) for task in tasks])

    def edit(self, id, http=None) -> TaskEditor:
        backoffice_actor()
        with _open_services() as services:
            task = next((task for task in services.list_tasks.execute() if task.name == str(id)), None)
        if task is None:
            raise UserFacingException("Esa tarea ya no existe.")
        simple = from_cron(task.cron)
        editor = TaskEditor(id=task.name, current=describe_cron(task.cron), missed=MissedChoice(task.missed.value))
        if simple.frequency == Frequency.DAILY:
            editor.frequency, editor.hour, editor.minute = FrequencyChoice.DAILY, simple.hour, simple.minute
        elif simple.frequency == Frequency.EVERY_HOURS:
            editor.frequency, editor.minute = FrequencyChoice.EVERY_HOURS, simple.minute
            editor.every_hours = EveryHoursChoice(simple.every_hours)
        return editor

    def save(self, editor: TaskEditor, http=None):
        actor = backoffice_actor()
        require_super_admin(actor, "cambiar tareas programadas")
        simple = SimpleSchedule(
            frequency=Frequency(_enum_value(FrequencyChoice, editor.frequency)),
            hour=int(editor.hour),
            minute=int(editor.minute),
            every_hours=int(_enum_value(EveryHoursChoice, editor.every_hours)),
        )
        try:
            cron = to_cron(simple)
        except InvalidCronError as error:
            raise UserFacingException(str(error)) from None
        with _open_services() as services:
            try:
                services.manage_tasks.reschedule(
                    editor.id, cron, MissedRun(_enum_value(MissedChoice, editor.missed)), actor
                )
            except ScheduleNotFoundError:
                raise UserFacingException("Esa tarea ya no existe.") from None
        return editor.id

    @list_toolbar_button("Lanzar ahora", confirmation_required=True)
    def run_now(self, rows: list[TaskRow]):
        """Start each selected task's flow now; its next time stays as it was."""
        actor = backoffice_actor()
        require_super_admin(actor, "lanzar tareas programadas")
        started = 0
        with _open_services() as services:
            for row in rows:
                try:
                    services.manage_tasks.run_now(row.id, actor)
                    started += 1
                except ScheduleNotFoundError:
                    continue
        return Message(f"Tareas lanzadas: {started}. Su resultado se ve en «Flujos».")
