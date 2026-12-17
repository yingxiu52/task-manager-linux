"""Permission-aware process control helpers."""

import math
from dataclasses import dataclass

import psutil


class ProcessIdentityChanged(Exception):
    """Raised when a PID no longer refers to the process shown in the UI."""


class ProtectedProcessInTree(Exception):
    """Raised when a requested process tree contains a protected process."""


@dataclass(frozen=True, slots=True)
class ProcessTreeEntry:
    pid: int
    started_at: float
    depth: int


@dataclass(frozen=True, slots=True)
class ProcessTreeSnapshot:
    entries: tuple[ProcessTreeEntry, ...]


@dataclass(frozen=True, slots=True)
class ProcessTreeResult:
    ended_count: int
    remaining_pids: tuple[int, ...]
    denied_pids: tuple[int, ...]


def _verified_process(pid: int, expected_started_at: float) -> psutil.Process:
    if expected_started_at <= 0:
        raise ProcessIdentityChanged("The process start time could not be verified.")

    process = psutil.Process(pid)
    actual_started_at = process.create_time()
    if not math.isclose(actual_started_at, expected_started_at, rel_tol=0.0, abs_tol=0.01):
        raise ProcessIdentityChanged("The PID now belongs to a different process.")
    return process


def terminate_process(pid: int, expected_started_at: float, timeout: float = 2.0) -> bool:
    """Send SIGTERM to the expected process and wait briefly for it to exit."""
    process = _verified_process(pid, expected_started_at)
    process.terminate()
    try:
        process.wait(timeout=timeout)
    except psutil.TimeoutExpired:
        return False
    return True


def capture_process_tree(
    pid: int,
    expected_started_at: float,
    protected_pid: int | None = None,
) -> ProcessTreeSnapshot:
    """Capture the selected process and its current descendants by identity."""
    root = _verified_process(pid, expected_started_at)
    descendants = root.children(recursive=True)

    captured: dict[int, tuple[float, int]] = {}
    for child in descendants:
        try:
            captured[child.pid] = (child.create_time(), child.ppid())
        except psutil.NoSuchProcess:
            continue

    if protected_pid is not None and protected_pid in captured:
        raise ProtectedProcessInTree(
            "This process tree contains Task Manager, so it cannot be ended from here."
        )

    depths: dict[int, int] = {}
    for child_pid, (_started_at, parent_pid) in captured.items():
        depth = 1
        seen = {child_pid}
        while parent_pid in captured and parent_pid not in seen:
            seen.add(parent_pid)
            depth += 1
            parent_pid = captured[parent_pid][1]
        depths[child_pid] = depth

    entries = [
        ProcessTreeEntry(child_pid, started_at, depths[child_pid])
        for child_pid, (started_at, _parent_pid) in captured.items()
    ]
    entries.sort(key=lambda entry: entry.depth, reverse=True)
    entries.append(ProcessTreeEntry(pid, expected_started_at, 0))
    return ProcessTreeSnapshot(tuple(entries))


def terminate_process_tree(
    snapshot: ProcessTreeSnapshot,
    timeout: float = 2.0,
) -> ProcessTreeResult:
    """Send SIGTERM to captured descendants first, then the selected process."""
    live: list[tuple[ProcessTreeEntry, psutil.Process]] = []
    for entry in snapshot.entries:
        try:
            process = _verified_process(entry.pid, entry.started_at)
            live.append((entry, process))
        except psutil.NoSuchProcess:
            continue

    signaled: list[psutil.Process] = []
    denied: list[int] = []
    for entry, process in live:
        try:
            process.terminate()
            signaled.append(process)
        except psutil.NoSuchProcess:
            continue
        except psutil.AccessDenied:
            denied.append(entry.pid)

    gone, alive = psutil.wait_procs(signaled, timeout=timeout)
    return ProcessTreeResult(
        ended_count=len(gone),
        remaining_pids=tuple(process.pid for process in alive),
        denied_pids=tuple(denied),
    )
