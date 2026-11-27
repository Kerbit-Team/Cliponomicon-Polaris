"""``SystemResources`` from the container limits (cgroup v2, then v1) or the machine (``/proc``)."""

import math
import os
from pathlib import Path

from app.shared.domain.workers import SystemResources

CGROUP = Path("/sys/fs/cgroup")
PROC_MEMINFO = Path("/proc/meminfo")
NO_LIMIT_V1 = 1 << 60  # cgroup v1 writes a huge number when there is no limit


def _read(path: Path) -> str | None:
    try:
        return path.read_text().strip()
    except OSError:
        return None


def _stat(path: Path) -> dict[str, int]:
    values = {}
    for line in (_read(path) or "").splitlines():
        name, _, value = line.partition(" ")
        if value.strip().isdigit():
            values[name] = int(value)
    return values


class ContainerResources(SystemResources):
    """Why it exists:
        Inside a container ``os.cpu_count()`` and ``/proc/meminfo`` show the
        whole machine, not the limits devops sets. Decision 20 counts on
        those limits: the maximum of processes comes from the cores and the
        memory limit from what the container may use. Page cache the kernel
        can drop does not count as used (as in ``docker stats``).
    """

    def __init__(self, root: Path = CGROUP, meminfo: Path = PROC_MEMINFO) -> None:
        self.root = root
        self.meminfo = meminfo

    def cpu_count(self) -> int:
        try:
            cores = len(os.sched_getaffinity(0))
        except (AttributeError, OSError):
            cores = os.cpu_count() or 1
        quota = self._cpu_quota()
        if quota is not None:
            cores = min(cores, max(math.ceil(quota), 1))
        return max(cores, 1)

    def _cpu_quota(self) -> float | None:
        v2 = _read(self.root / "cpu.max")
        if v2:
            limit, _, period = v2.partition(" ")
            if limit != "max" and limit.isdigit() and period.isdigit() and int(period):
                return int(limit) / int(period)
            return None
        limit, period = _read(self.root / "cpu" / "cpu.cfs_quota_us"), _read(self.root / "cpu" / "cpu.cfs_period_us")
        if limit and period and limit.lstrip("-").isdigit() and int(limit) > 0 and period.isdigit() and int(period):
            return int(limit) / int(period)
        return None

    def memory_percent(self) -> float | None:
        used_limit = self._cgroup_memory()
        if used_limit is None:
            used_limit = self._machine_memory()
        if used_limit is None:
            return None
        used, limit = used_limit
        return round(100 * used / limit, 1) if limit else None

    def _cgroup_memory(self) -> tuple[int, int] | None:
        limit = _read(self.root / "memory.max")
        current = _read(self.root / "memory.current")
        if limit and current and limit != "max" and limit.isdigit() and current.isdigit():
            cache = _stat(self.root / "memory.stat").get("inactive_file", 0)
            return max(int(current) - cache, 0), int(limit)
        v1 = self.root / "memory"
        limit, current = _read(v1 / "memory.limit_in_bytes"), _read(v1 / "memory.usage_in_bytes")
        if limit and current and limit.isdigit() and current.isdigit() and int(limit) < NO_LIMIT_V1:
            cache = _stat(v1 / "memory.stat").get("total_inactive_file", 0)
            return max(int(current) - cache, 0), int(limit)
        return None

    def _machine_memory(self) -> tuple[int, int] | None:
        info = {}
        for line in (_read(self.meminfo) or "").splitlines():
            name, _, rest = line.partition(":")
            number = rest.strip().split(" ")[0]
            if number.isdigit():
                info[name] = int(number)
        total, available = info.get("MemTotal"), info.get("MemAvailable")
        if not total or available is None:
            return None
        return total - available, total
