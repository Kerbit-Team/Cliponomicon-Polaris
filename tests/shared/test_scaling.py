import pytest

from app.shared.domain.workers import CrewState, ScalingPolicy, SupervisorConfig
from app.shared.infrastructure.workers.resources import ContainerResources

CONFIG = SupervisorConfig(min_processes=1, max_processes=3, idle_seconds=120, memory_limit_percent=85, cooldown_seconds=15)


class Clock:
    def __init__(self) -> None:
        self.value = 1000.0

    def __call__(self) -> float:
        return self.value


def _state(size=1, busy=0, waiting=0, memory=50.0, cores=8) -> CrewState:
    return CrewState(size=size, busy=busy, waiting=waiting, memory_percent=memory, cores=cores)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.mark.unit
def test_jobs_waiting_add_one_process_at_a_time_up_to_the_maximum(clock) -> None:
    policy = ScalingPolicy(clock)

    assert policy.decide(CONFIG, _state(size=1, busy=1, waiting=20)).target == 2
    clock.value += 14
    assert policy.decide(CONFIG, _state(size=2, busy=2, waiting=20)).target == 2  # waits between changes
    clock.value += 1
    decision = policy.decide(CONFIG, _state(size=2, busy=2, waiting=20))
    assert (decision.target, decision.reason) == (3, "backlog")
    clock.value += 60
    assert policy.decide(CONFIG, _state(size=3, busy=3, waiting=20)).target == 3  # the top


@pytest.mark.unit
@pytest.mark.parametrize(("memory", "grows"), [(85.0, False), (84.9, True), (None, True)])
def test_memory_over_its_limit_stops_growth_and_unknown_memory_does_not(clock, memory, grows) -> None:
    decision = ScalingPolicy(clock).decide(CONFIG, _state(size=1, busy=1, waiting=5, memory=memory))
    assert decision.target == (2 if grows else 1)


@pytest.mark.unit
def test_one_process_goes_after_a_whole_idle_period_and_never_under_the_minimum(clock) -> None:
    policy = ScalingPolicy(clock)
    assert policy.decide(CONFIG, _state(size=3, busy=1)).target == 3  # idle starts now
    clock.value += 119
    assert policy.decide(CONFIG, _state(size=3, busy=1)).target == 3
    clock.value += 1
    decision = policy.decide(CONFIG, _state(size=3, busy=1))
    assert (decision.target, decision.reason) == (2, "idle")
    clock.value += 60
    assert policy.decide(CONFIG, _state(size=2, busy=0)).target == 2  # a whole period again
    clock.value += 60
    assert policy.decide(CONFIG, _state(size=2, busy=0)).target == 1
    clock.value += 500
    assert policy.decide(CONFIG, _state(size=1, busy=0)).target == 1


@pytest.mark.unit
def test_work_coming_back_resets_the_idle_period(clock) -> None:
    policy = ScalingPolicy(clock)
    policy.decide(CONFIG, _state(size=2, busy=1))
    clock.value += 100
    policy.decide(CONFIG, _state(size=2, busy=2))  # everyone busy: not idle
    clock.value += 100
    assert policy.decide(CONFIG, _state(size=2, busy=1)).target == 2


@pytest.mark.unit
def test_minimum_and_maximum_apply_at_once_and_nats_down_changes_nothing_else(clock) -> None:
    policy = ScalingPolicy(clock)
    assert policy.decide(CONFIG, _state(size=0)).reason == "minimum"
    assert policy.decide(CONFIG, _state(size=5)).reason == "maximum"  # even right after a change
    assert policy.decide(CONFIG, _state(size=2, waiting=None)).target == 2
    clock.value += 1000
    assert policy.decide(CONFIG, _state(size=2, busy=0, waiting=None)).target == 2


@pytest.mark.unit
def test_the_automatic_maximum_comes_from_the_cores(clock) -> None:
    automatic = SupervisorConfig(max_processes=0, cooldown_seconds=0)
    policy = ScalingPolicy(clock)
    assert policy.decide(automatic, _state(size=3, busy=3, waiting=9, cores=4)).target == 3
    assert policy.decide(automatic, _state(size=2, busy=2, waiting=9, cores=4)).target == 3


def _files(root, files: dict[str, str]):
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    return root


@pytest.mark.unit
def test_container_limits_win_over_the_machine(tmp_path) -> None:
    root = _files(
        tmp_path / "cg",
        {
            "cpu.max": "150000 100000",
            "memory.max": "1000",
            "memory.current": "700",
            "memory.stat": "anon 400\ninactive_file 200\n",
        },
    )
    resources = ContainerResources(root=root, meminfo=tmp_path / "none")

    assert resources.cpu_count() == min(2, len(__import__("os").sched_getaffinity(0)))  # 1.5 cores → 2
    assert resources.memory_percent() == 50.0  # (700 − 200 of cache) / 1000


@pytest.mark.unit
def test_without_limits_it_reads_the_machine(tmp_path) -> None:
    import os

    root = _files(tmp_path / "cg", {"cpu.max": "max 100000", "memory.max": "max", "memory.current": "5"})
    meminfo = _files(tmp_path, {"meminfo": "MemTotal:       1000 kB\nMemAvailable:    250 kB\n"}) / "meminfo"
    resources = ContainerResources(root=root, meminfo=meminfo)

    assert resources.cpu_count() == len(os.sched_getaffinity(0))
    assert resources.memory_percent() == 75.0


@pytest.mark.unit
def test_cgroup_v1_limits_and_nothing_readable(tmp_path) -> None:
    root = _files(
        tmp_path / "cg",
        {
            "cpu/cpu.cfs_quota_us": "100000",
            "cpu/cpu.cfs_period_us": "100000",
            "memory/memory.limit_in_bytes": "2000",
            "memory/memory.usage_in_bytes": "1000",
            "memory/memory.stat": "total_inactive_file 500\n",
        },
    )
    assert ContainerResources(root=root, meminfo=tmp_path / "none").cpu_count() == 1
    assert ContainerResources(root=root, meminfo=tmp_path / "none").memory_percent() == 25.0
    assert ContainerResources(root=tmp_path / "empty", meminfo=tmp_path / "none").memory_percent() is None
