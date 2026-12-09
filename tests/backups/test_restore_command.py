"""``app restore`` and ``app maintenance`` (B-080, decision 38c): the order of the steps and what a failure leaves."""

import io
from datetime import datetime

import pytest

from app.bootstrap.restore_cli import RestoreSteps, run_maintenance, run_restore
from app.modules.accounts.entrypoints.cli import CommandError, ConsoleIO
from app.modules.backups.domain.model import BackupKind
from app.modules.backups.domain.restore import RestoreError, RestoreFile, RestorePlan, TargetChanges
from app.shared.domain.maintenance import MaintenanceState, MaintenanceSwitch, MaintenanceUnavailableError

NOW = datetime(2026, 12, 8, 12, 0)


class FakeSwitch(MaintenanceSwitch):
    def __init__(self, broken: bool = False) -> None:
        self.current: MaintenanceState | None = None
        self.broken = broken

    def state(self):
        if self.broken:
            raise MaintenanceUnavailableError("down")
        return self.current

    def turn_on(self, state) -> None:
        if self.broken:
            raise MaintenanceUnavailableError("down")
        self.current = state

    def turn_off(self) -> None:
        if self.broken:
            raise MaintenanceUnavailableError("down")
        self.current = None


def console(*answers: str) -> ConsoleIO:
    pending = list(answers)
    return ConsoleIO(stdout=io.StringIO(), stderr=io.StringIO(), prompt=lambda _text: pending.pop(0))


class Scenario:
    def __init__(self, kind: BackupKind = BackupKind.VIDEOS, destination: str | None = "NAS") -> None:
        self.log: list[str] = []
        self.switch = FakeSwitch()
        self.busy = [0]
        self.plan = RestorePlan(
            kind=kind, path="/backups/polaris/videos/c/20261206T043000Z", instance="polaris",
            created_at="2026-12-06T04:30:00Z", database="/backups/x/database.sql.gz", database_sha256="s",
            chain=["a"], files=[RestoreFile("originals/a", "/r", 3, 1, "s")],
        )
        self.destination = destination
        self.fail_at: str | None = None
        self.steps = RestoreSteps(
            prepare=self._prepare,
            instance_name=lambda: "polaris",
            database_destination=lambda: self.destination,
            switch=self.switch,
            jobs_in_flight=self._jobs,
            running_jobs=lambda: ["media.clip.processing · transcode"],
            backup_current=lambda: self._step("backup", "/backups/polaris/database/now.sql.gz"),
            load_database=lambda source: self._step(f"load {source}"),
            restore_videos=lambda plan, _progress: self._step("videos", TargetChanges([], [], 1)),
            migrate=lambda: self._step("migrate"),
            purge_queues=lambda: self._step("purge"),
            read_record=lambda: self._step("read record", "record"),
            put_back_record=lambda record, _plan: self._step(f"put back {record}"),
            now=lambda: NOW,
            sleep=lambda _seconds: self.log.append("sleep"),
            clock=lambda: 0.0,
        )

    def _prepare(self, path, progress):
        self.log.append("prepare")
        if self.fail_at == "prepare":
            raise RestoreError("El checksum de x no coincide con el del manifest")
        return self.plan

    def _jobs(self) -> int:
        self.log.append(f"jobs {self.busy[0]} maintenance={self.switch.current is not None}")
        value = self.busy[0]
        self.busy[0] = max(value - 1, 0)
        return value

    def _step(self, name: str, result=None):
        self.log.append(f"{name} maintenance={self.switch.current is not None}")
        if self.fail_at is not None and name.startswith(self.fail_at):
            raise RuntimeError(f"{name} broke")
        return result


@pytest.mark.unit
def test_a_restore_checks_confirms_waits_saves_loads_migrates_and_reopens_in_that_order() -> None:
    scenario = Scenario()
    scenario.busy[0] = 1
    terminal = console("polaris")

    assert run_restore(scenario.plan.path, scenario.steps, terminal) == 0

    assert scenario.log == [
        "prepare",
        "sleep",
        "jobs 1 maintenance=True",
        "sleep",
        "jobs 0 maintenance=True",
        "backup maintenance=True",
        "read record maintenance=True",
        "load /backups/x/database.sql.gz maintenance=True",
        "videos maintenance=True",
        "migrate maintenance=True",
        "put back record maintenance=True",
        "purge maintenance=True",
    ]
    assert scenario.switch.current is None
    output = terminal.stdout.getvalue()
    assert "media.clip.processing · transcode" in output and "Restaurada" in output
    assert "Antes se guarda una copia de la base actual en «NAS»" in output


@pytest.mark.unit
def test_a_database_copy_leaves_the_videos_alone() -> None:
    scenario = Scenario(kind=BackupKind.DATABASE)

    assert run_restore(scenario.plan.path, scenario.steps, console("polaris")) == 0

    assert not any(line.startswith("videos") for line in scenario.log)


@pytest.mark.unit
def test_a_copy_that_is_not_whole_or_a_wrong_name_touches_nothing() -> None:
    broken = Scenario()
    broken.fail_at = "prepare"
    with pytest.raises(CommandError, match="No se ha tocado nada"):
        run_restore(broken.plan.path, broken.steps, console())
    assert broken.log == ["prepare"]

    wrong = Scenario()
    with pytest.raises(CommandError, match="no coincide"):
        run_restore(wrong.plan.path, wrong.steps, console("other"))
    assert wrong.log == ["prepare"] and wrong.switch.current is None


@pytest.mark.unit
def test_without_nats_maintenance_cannot_go_on_and_nothing_is_touched() -> None:
    scenario = Scenario()
    scenario.steps.switch = FakeSwitch(broken=True)

    with pytest.raises(CommandError, match="mantenimiento"):
        run_restore(scenario.plan.path, scenario.steps, console("polaris"))

    assert scenario.log == ["prepare"]


@pytest.mark.unit
def test_ctrl_c_while_waiting_for_the_jobs_turns_maintenance_off() -> None:
    scenario = Scenario()

    def interrupted() -> int:
        raise KeyboardInterrupt

    scenario.steps.jobs_in_flight = interrupted

    with pytest.raises(KeyboardInterrupt):
        run_restore(scenario.plan.path, scenario.steps, console("polaris"))

    assert scenario.switch.current is None
    assert not any(line.startswith(("backup", "load")) for line in scenario.log)


@pytest.mark.unit
def test_a_failed_copy_of_the_current_database_stops_before_loading_and_reopens() -> None:
    scenario = Scenario()
    scenario.fail_at = "backup"
    terminal = console("polaris")

    with pytest.raises(CommandError, match="backup broke"):
        run_restore(scenario.plan.path, scenario.steps, terminal)

    assert scenario.switch.current is None
    assert not any(line.startswith("load") for line in scenario.log)


@pytest.mark.unit
def test_without_a_database_destination_it_warns_and_restores_without_saving() -> None:
    scenario = Scenario(destination=None)
    terminal = console("polaris")

    assert run_restore(scenario.plan.path, scenario.steps, terminal) == 0

    assert "No hay destino para la base" in terminal.stdout.getvalue()
    assert not any(line.startswith("backup") for line in scenario.log)


@pytest.mark.unit
def test_a_failure_after_loading_leaves_maintenance_on_and_says_how_to_go_on() -> None:
    scenario = Scenario()
    scenario.fail_at = "migrate"
    terminal = console("polaris")

    assert run_restore(scenario.plan.path, scenario.steps, terminal) == 1

    assert scenario.switch.current is not None
    assert "app maintenance off" in terminal.stderr.getvalue()
    assert not any(line.startswith("purge") for line in scenario.log)


@pytest.mark.unit
def test_maintenance_goes_on_and_off_by_hand_and_says_its_state() -> None:
    switch, terminal = FakeSwitch(), console()

    run_maintenance("on", switch, terminal, lambda: NOW)
    run_maintenance("status", switch, terminal, lambda: NOW)
    run_maintenance("off", switch, terminal, lambda: NOW)
    run_maintenance("status", switch, terminal, lambda: NOW)

    lines = terminal.stdout.getvalue().splitlines()
    assert "activado desde 2026-12-08 12:00:00 (app maintenance on)" in lines[1]
    assert lines[-1] == "Mantenimiento: desactivado."
    with pytest.raises(CommandError, match="NATS"):
        run_maintenance("on", FakeSwitch(broken=True), terminal, lambda: NOW)
