"""Linux process wait-channel and systemd-unit inspection helpers."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import os

import psutil

from ...core.monitor import ProcessRecord


class ProcessInspectionError(RuntimeError):
    """Raised when a process cannot be inspected safely."""


@dataclass(frozen=True, slots=True)
class ThreadWaitRecord:
    thread_id: int
    name: str
    state: str
    wait_channel: str


def systemd_service_for_process(record: ProcessRecord) -> str | None:
    """Return the closest .service unit from the process cgroup, if any."""
    _verify_process(record)
    cgroup_path = Path(f"/proc/{record.pid}/cgroup")
    try:
        content = cgroup_path.read_text(encoding="utf-8", errors="replace")
    except PermissionError as error:
        raise ProcessInspectionError("Linux denied access to the process cgroup.") from error
    except OSError as error:
        raise ProcessInspectionError(str(error)) from error

    units = []
    for line in content.splitlines():
        _hierarchy, _controllers, path = line.partition(":")
        _controllers, _separator, cgroup = path.partition(":")
        for component in cgroup.split("/"):
            if component.endswith(".service"):
                units.append(component)
    return units[-1] if units else None


def read_thread_wait_records(record: ProcessRecord) -> list[ThreadWaitRecord]:
    """Read thread states and /proc wait channels for one verified process.

    Linux exposes a kernel wait channel, not the full dependency chain that
    Windows Task Manager calls a Wait Chain.
    """
    if os.name != "posix" or not Path("/proc").is_dir():
        raise ProcessInspectionError("Thread wait-channel details are available only on Linux.")
    _verify_process(record)
    task_dir = Path(f"/proc/{record.pid}/task")
    try:
        thread_dirs = sorted(
            (path for path in task_dir.iterdir() if path.name.isdigit()),
            key=lambda path: int(path.name),
        )
    except PermissionError as error:
        raise ProcessInspectionError("Linux denied access to this process's thread list.") from error
    except OSError as error:
        raise ProcessInspectionError(str(error)) from error

    records = []
    for thread_dir in thread_dirs:
        try:
            thread_id = int(thread_dir.name)
            name = (thread_dir / "comm").read_text(encoding="utf-8", errors="replace").strip()
            stat = (thread_dir / "stat").read_text(encoding="utf-8", errors="replace")
            closing_parenthesis = stat.rfind(")")
            tail = stat[closing_parenthesis + 1:].split() if closing_parenthesis >= 0 else []
            state_code = tail[0] if tail else "?"
            state = {
                "R": "Running",
                "S": "Interruptible sleep",
                "D": "Uninterruptible sleep",
                "T": "Stopped",
                "t": "Tracing stop",
                "Z": "Zombie",
                "I": "Idle",
                "X": "Dead",
            }.get(state_code, f"Unknown ({state_code})")
            try:
                wait_channel = (thread_dir / "wchan").read_text(
                    encoding="utf-8", errors="replace"
                ).strip()
                if not wait_channel or wait_channel == "0":
                    wait_channel = "—"
            except PermissionError:
                wait_channel = "Permission denied"
            records.append(ThreadWaitRecord(
                thread_id=thread_id,
                name=name or f"Thread {thread_id}",
                state=state,
                wait_channel=wait_channel,
            ))
        except FileNotFoundError:
            # A thread can exit while the table is being read.
            continue
        except PermissionError:
            records.append(ThreadWaitRecord(
                thread_id=int(thread_dir.name),
                name=f"Thread {thread_dir.name}",
                state="Permission denied",
                wait_channel="Permission denied",
            ))
    _verify_process(record)
    return records


def _verify_process(record: ProcessRecord) -> psutil.Process:
    if record.started_at <= 0:
        raise ProcessInspectionError("The process start time is unavailable, so its PID cannot be verified safely.")
    try:
        process = psutil.Process(record.pid)
        if abs(process.create_time() - record.started_at) > 0.01:
            raise ProcessInspectionError("The PID now belongs to a different process.")
        return process
    except psutil.NoSuchProcess as error:
        raise ProcessInspectionError("The process has already exited.") from error
    except psutil.AccessDenied as error:
        raise ProcessInspectionError("Linux denied access to verify this process.") from error
