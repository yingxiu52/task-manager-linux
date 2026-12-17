"""Read live process and system statistics through psutil."""

from dataclasses import dataclass
import time

import psutil


@dataclass(slots=True)
class ProcessRecord:
    pid: int
    name: str
    username: str
    status: str
    cpu_percent: float
    memory_bytes: int
    disk_rate: float | None
    command: str
    started_at: float = 0.0
    cpu_time_seconds: float = 0.0
    disk_read_bytes: int | None = None
    disk_write_bytes: int | None = None
    nice: int | None = None
    parent_pid: int | None = None


@dataclass(slots=True)
class SystemSnapshot:
    cpu_percent: float
    cpu_count: int
    memory_used: int
    memory_available: int
    memory_total: int
    memory_percent: float
    disk_rate: float
    disk_percent: float
    network_rate: float


class SystemMonitor:
    def __init__(self) -> None:
        self._last_sample_time = time.monotonic()
        self._last_disk = psutil.disk_io_counters()
        self._last_network = psutil.net_io_counters()
        self._process_io: dict[int, tuple[int, float]] = {}
        psutil.cpu_percent(interval=None)

    def sample_system(self) -> SystemSnapshot:
        now = time.monotonic()
        elapsed = max(now - self._last_sample_time, 0.001)
        cpu_percent = psutil.cpu_percent(interval=None)
        memory = psutil.virtual_memory()

        disk = psutil.disk_io_counters()
        disk_rate = 0.0
        if disk and self._last_disk:
            transferred = (
                disk.read_bytes + disk.write_bytes
                - self._last_disk.read_bytes - self._last_disk.write_bytes
            )
            disk_rate = max(transferred, 0) / elapsed
        self._last_disk = disk

        network = psutil.net_io_counters()
        network_rate = 0.0
        if network and self._last_network:
            transferred = (
                network.bytes_recv + network.bytes_sent
                - self._last_network.bytes_recv - self._last_network.bytes_sent
            )
            network_rate = max(transferred, 0) / elapsed
        self._last_network = network
        self._last_sample_time = now

        root_disk = psutil.disk_usage("/")
        return SystemSnapshot(
            cpu_percent=cpu_percent,
            cpu_count=psutil.cpu_count(logical=True) or 1,
            memory_used=memory.used,
            memory_available=memory.available,
            memory_total=memory.total,
            memory_percent=memory.percent,
            disk_rate=disk_rate,
            disk_percent=root_disk.percent,
            network_rate=network_rate,
        )

    def sample_processes(self) -> list[ProcessRecord]:
        now = time.monotonic()
        records: list[ProcessRecord] = []
        seen_pids: set[int] = set()

        processes = psutil.process_iter(
            attrs=[
                "pid", "ppid", "name", "username", "status", "memory_info",
                "cmdline", "nice",
            ]
        )
        for process in processes:
            try:
                info = process.info
                pid = int(info["pid"])
                parent_pid_value = info.get("ppid")
                parent_pid = (
                    int(parent_pid_value) if parent_pid_value is not None else None
                )
                name = info.get("name") or f"Process {pid}"
                username = info.get("username") or "Unknown user"
                status = info.get("status") or "unknown"
                nice_value = info.get("nice")
                nice = int(nice_value) if nice_value is not None else None
                cpu_percent = process.cpu_percent(interval=None)
                memory_info = info.get("memory_info")
                memory_bytes = memory_info.rss if memory_info else 0
                command = " ".join(info.get("cmdline") or [])
                try:
                    cpu_times = process.cpu_times()
                    cpu_time_seconds = cpu_times.user + cpu_times.system
                except (psutil.AccessDenied, OSError):
                    cpu_time_seconds = 0.0
                try:
                    started_at = process.create_time()
                except (psutil.AccessDenied, OSError):
                    started_at = 0.0

                disk_rate = None
                disk_read_bytes = None
                disk_write_bytes = None
                try:
                    io = process.io_counters()
                    if io:
                        disk_read_bytes = int(io.read_bytes)
                        disk_write_bytes = int(io.write_bytes)
                        io_bytes = io.read_bytes + io.write_bytes
                        previous = self._process_io.get(pid)
                        if previous:
                            old_bytes, old_time = previous
                            elapsed = max(now - old_time, 0.001)
                            disk_rate = max(io_bytes - old_bytes, 0) / elapsed
                        self._process_io[pid] = (io_bytes, now)
                except (psutil.AccessDenied, OSError):
                    pass

                records.append(ProcessRecord(
                    pid=pid,
                    name=name,
                    username=username,
                    status=status,
                    cpu_percent=cpu_percent,
                    memory_bytes=memory_bytes,
                    disk_rate=disk_rate,
                    command=command,
                    started_at=started_at,
                    cpu_time_seconds=cpu_time_seconds,
                    disk_read_bytes=disk_read_bytes,
                    disk_write_bytes=disk_write_bytes,
                    nice=nice,
                    parent_pid=parent_pid,
                ))
                seen_pids.add(pid)
            except (
                psutil.NoSuchProcess,
                psutil.AccessDenied,
                psutil.ZombieProcess,
                OSError,
                ValueError,
            ):
                continue

        self._process_io = {
            pid: sample for pid, sample in self._process_io.items() if pid in seen_pids
        }
        return records
